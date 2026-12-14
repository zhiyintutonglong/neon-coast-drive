#!/usr/bin/env python3
"""NEON COAST 自托管联机中继（零依赖，Python 3 标准库即可）
同时提供两种协议，客户端用 URL 参数指定：
  1) MQTT over WebSocket : ?mqtt=ws://<host>:9001/mqtt
  2) ntfy 兼容 HTTP+WS   : ?ntfy=http://<host>:9001
同一 WiFi 下手机与电脑直连，或部署到任意免费容器后公网联机。
用法: python3 relay_server.py [端口]   默认 9001
"""
import socket, threading, hashlib, base64, struct, sys, json, time, re, urllib.parse

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 9001
HOST = '0.0.0.0'
clients = {}   # conn -> {'sub': filter, 'ntfy': topic}
lock = threading.Lock()

def log(*a): print('[relay]', *a, flush=True)

def ws_accept(key):
    return base64.b64encode(hashlib.sha1(
        (key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest()).decode()

def read_exact(c, n):
    b = b''
    while len(b) < n:
        d = c.recv(n - len(b))
        if not d: raise EOFError
        b += d
    return b

def recv_frame(c):
    h = read_exact(c, 2)
    op, ln, mask = h[0] & 0x0f, h[1] & 0x7f, h[1] & 0x80
    if ln == 126: ln = struct.unpack('!H', read_exact(c, 2))[0]
    elif ln == 127: ln = struct.unpack('!Q', read_exact(c, 8))[0]
    mk = read_exact(c, 4) if mask else None
    data = read_exact(c, ln)
    if mk: data = bytes(b ^ mk[i % 4] for i, b in enumerate(data))
    return op, data

def send_frame(c, data, op=2):
    n = len(data)
    hdr = bytes([0x80 | op])
    if n < 126: hdr += bytes([n])
    elif n < 65536: hdr += bytes([126]) + struct.pack('!H', n)
    else: hdr += bytes([127]) + struct.pack('!Q', n)
    with lock:
        try: c.sendall(hdr + data)
        except Exception: pass

def mqtt_packets(buf):
    out, p = [], 0
    while p < len(buf):
        if len(buf) - p < 2: break
        mul, ln, d, i, ok = 1, 0, 0, p + 1, False
        while i < len(buf):
            d = buf[i]; i += 1; ln += (d & 127) * mul; mul *= 128
            if not (d & 128): ok = True; break
        if not ok: break
        e = i + ln
        if e > len(buf): break
        out.append((buf[p], buf[i:e], buf[p:e])); p = e
    return out, buf[p:]

def sub_filters(body):
    fs=[];p=2
    while p+2<=len(body):
        ln=(body[p]<<8)|body[p+1];p+=2
        if p+ln>len(body):break
        fs.append(body[p:p+ln].decode('latin1'));p+=ln+1
    return fs

def topic_of(buf):
    ln = (buf[0] << 8) | buf[1]
    return buf[2:2+ln].decode('latin1')

def matches(f, topic):
    if not f: return False
    if f.endswith('/+'): return topic.startswith(f[:-1])
    if f.endswith('/#'): return topic.startswith(f[:-1])
    return f == topic

def mqtt_payload(raw):
    try:
        i, mul, ln = 1, 1, 0
        while True:
            d = raw[i]; i += 1; ln += (d & 127) * mul; mul *= 128
            if not (d & 128): break
        tl = (raw[i] << 8) | raw[i+1]
        return raw[i+2+tl:i+ln]
    except Exception:
        return b''

def broadcast(sender, raw, topic):
    import re
    rm = re.search(r'r(\d+)', topic)
    if '/sig/' in topic: nt = 'neoncoast-v3-sig'
    elif '/lobby/' in topic: nt = 'neoncoast-v3-lobby'   # 全服榜单/大厅：跨协议也要送到
    else: nt = ('neoncoast-v3-r' + rm.group(1) if rm else None)
    payload = mqtt_payload(raw)
    with lock: peers = [(x, v) for x, v in clients.items() if x is not sender]
    for x, v in peers:
        if v.get('subs') and any(matches(f,topic) for f in v['subs']): send_frame(x, raw, 2)
        elif v.get('ntfy') and nt and nt in v['ntfy'].lstrip('/').split(','):
            send_frame(x, json.dumps({'event': 'message', 'message': payload.decode('utf-8', 'replace')}).encode(), 1)

def mqStr(s):
    b = s.encode('utf-8')
    return bytes([len(b) >> 8, len(b) & 255]) + b

def mqLen(n):
    o = bytearray()
    while True:
        d = n % 128; n //= 128
        if n > 0: d |= 128
        o.append(d)
        if n == 0: return bytes(o)

def mqtt_pub_raw(t, payload):
    b = mqStr(t) + payload
    return bytes([0x30]) + mqLen(len(b)) + bytes(b)

def broadcast_ntfy(topic, body):
    with lock: peers = [(x, v) for x, v in clients.items()]
    import re
    rm = re.search(r'r(\d+)', topic)
    try: bd = json.loads(body.decode('utf-8','replace'))
    except Exception: bd = {}
    if 'lobby' in topic:
        mt = 'neoncoast/v3/lobby/r' + str(bd.get('r', 0))
    elif 'sig' in topic:
        mt = 'neoncoast/v3/sig/' + str(bd.get('code',''))
    else:
        mt = ('neoncoast/v3/r' + rm.group(1) + '/p') if rm else ('neoncoast/v3/' + topic)
    msg = json.dumps({'event': 'message', 'topic': topic,
                      'message': body.decode('utf-8', 'replace')}).encode()
    for x, v in peers:
        # ntfy 支持逗号分隔多主题订阅（房间 + 大厅）
        nt = (v.get('ntfy') or '').lstrip('/').split(',')
        if topic in nt:
            send_frame(x, msg, 1)
        elif v.get('subs') and any(matches(f,mt) for f in v['subs']):
            send_frame(x, mqtt_pub_raw(mt, body), 2)

ntfy_cache=[]   # 模拟 ntfy.sh 的消息缓存：供 Actions 聚合脚本 poll 拉取

def http_response(c, code=200, body=b'', ctype='text/plain', extra=''):
    c.sendall(('HTTP/1.1 %d OK\r\nContent-Type: %s\r\nContent-Length: %d\r\n'
               'Access-Control-Allow-Origin: *\r\nAccess-Control-Allow-Methods: POST, GET, OPTIONS\r\n'
               'Access-Control-Allow-Headers: *\r\n%s\r\n' % (code, ctype, len(body), extra)).encode() + body)

def handle(c):
    try:
        req = b''
        while b'\r\n\r\n' not in req and len(req) < 65536: req += read_exact(c, 1)
        head, rest = req.split(b'\r\n\r\n', 1)
        lines = head.decode('latin1').split('\r\n')
        first = lines[0].split(' ')
        method, path = first[0], first[1]
        hdrs = {}
        for l in lines[1:]:
            if ':' in l:
                k, v = l.split(':', 1); hdrs[k.lower().strip()] = v.strip()
        is_ws = hdrs.get('upgrade', '').lower() == 'websocket'
        if not is_ws:
            if method == 'OPTIONS': http_response(c, 200); return
            if method == 'POST' and path and path != '/':
                ln = int(hdrs.get('content-length', '0'))
                body = rest + read_exact(c, ln - len(rest)) if ln > len(rest) else rest[:ln]
                topic = path.lstrip('/')
                # ntfy 发布：同时推给 ntfy 订阅者与兼容的 MQTT 订阅者
                broadcast_ntfy(topic, body)
                with lock:
                    ntfy_cache.append({'topic':topic,'message':body.decode('utf-8','replace'),'time':time.time()})
                    if len(ntfy_cache)>5000: ntfy_cache.pop(0)
                log('POST', topic, len(body), body[:110].decode('utf-8','replace'))
                http_response(c, 200, b'OK')
            elif method == 'GET' and '/json' in path:
                # 与 ntfy.sh 一致：支持多主题逗号、since=<秒>s 时间窗
                topic = path.split('/json')[0].lstrip('/')
                qs = urllib.parse.parse_qs(path.split('?',1)[1] if '?' in path else '')
                since = qs.get('since',['all'])[0]
                win = float(since[:-1]) if since.endswith('s') and since[:-1].replace('.','').isdigit() else 0
                topics = set(topic.split(','))
                with lock:
                    items = [x for x in ntfy_cache if x['topic'] in topics
                             and (not win or time.time()-x.get('time',0) <= win)]
                out = ''.join(json.dumps({k:v for k,v in x.items() if k!='time'},
                                         ensure_ascii=False)+'\n' for x in items)
                http_response(c, 200, out.encode('utf-8'), 'application/x-ndjson')
            else:
                http_response(c, 200, b'NEON COAST relay OK. Use ?mqtt= or ?ntfy=\n')
            return
        key = hdrs.get('sec-websocket-key', '')
        c.sendall(('HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n'
                   'Connection: Upgrade\r\nSec-WebSocket-Accept: ' + ws_accept(key) + '\r\n\r\n').encode())
        ntfy_topic = path[:-3] if path.endswith('/ws') else None
        with lock: clients[c] = {'subs': [], 'ntfy': ntfy_topic.lstrip('/') if ntfy_topic else None}
        log('WS CONNECT', path, 'ntfy=' + str(ntfy_topic))
        residual = b''
        while True:
            op, data = recv_frame(c)
            if op == 8: break
            if op in (9, 10): send_frame(c, data, 0xA if op == 9 else 0x9); continue
            if op not in (1, 2): continue
            residual += data
            pkts, residual = mqtt_packets(residual)
            for h, body, raw in pkts:
                t = h >> 4
                if ntfy_topic is not None: continue
                if t == 1: send_frame(c, bytes([0x20, 0x02, 0x00, 0x00]), 2)
                elif t == 8:
                    pid = body[0:2]; fs = sub_filters(body)
                    with lock: clients[c]['subs'] = fs
                    send_frame(c, bytes([0x90, 0x02+len(fs)]) + pid + bytes([0])*len(fs), 2)
                elif t == 3: broadcast(c, raw, topic_of(body))
                elif t == 12: send_frame(c, bytes([0xD0, 0x00]), 2)
    except Exception as e:
        pass
    finally:
        with lock: clients.pop(c, None)
        try: c.close()
        except Exception: pass
        log('DISCONNECT')

def main():
    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind((HOST, PORT)); s.listen(32)
    log('READY on 0.0.0.0:%d' % PORT)
    log('client params: ?mqtt=ws://<ip>:%d/mqtt  or  ?ntfy=http://<ip>:%d' % (PORT, PORT))
    while True:
        c, addr = s.accept()
        threading.Thread(target=handle, args=(c,), daemon=True).start()

main()
