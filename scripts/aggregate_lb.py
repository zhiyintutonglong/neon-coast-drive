#!/usr/bin/env python3
"""聚合全服跑单成绩 → 权威历史榜 leaderboard.json，并产出「同源桥」数据。

数据源：多主机(LB_NTFY_HOSTS) × 双主题（neoncoast-v3-lb 专用归档 + neoncoast-v3-lobby 联机大厅广播）。
存档：本仓库 leaderboard.json，永久累积；每条完赛独立上榜（只去掉重播包），按耗时升序。

同源桥（V4.1）：GitHub Actions 的出口与玩家手机不同，它能访问公共主题与公共中继。
脚本把「近期缓存成绩」与「中继连通探测」一并写进同源 leaderboard.json，
于是页面轮询 github.io 同源文件即可拿到全服近期成绩，不必跨域访问 ntfy.sh。
这对国内移动网络 / 微信内置浏览器把 ntfy.sh 挡掉的情况尤其关键。

运行：GitHub Actions 每 5 分钟一次，无新增成绩则不提交。
"""
import json, urllib.request, datetime, os, socket, ssl, time
from concurrent.futures import ThreadPoolExecutor

TOPIC = os.environ.get('LB_TOPIC', 'neoncoast-v3-lb')
# 成绩的第二条腿：前端完赛时同时往「联机已经在用的大厅主题」广播一份。
# 手机若 POST 不到专用归档主题、却能维持联机心跳，归档仍能从大厅把成绩捞回来。
LOBBY_TOPIC = os.environ.get('LB_LOBBY_TOPIC', 'neoncoast-v3-lobby')
TOPICS = [(TOPIC, 'all'), (LOBBY_TOPIC, '30m')]
HOST = os.environ.get('LB_NTFY_HOST', 'https://ntfy.sh')
# 多个独立上报主机（逗号分隔）：前端 ?lbhost= 与自建中继的写入出口，
# 归档从每个主机都拉一遍，任何一个可达就能把成绩收进权威档。
HOSTS = [h.strip().rstrip('/') for h in
         os.environ.get('LB_NTFY_HOSTS', HOST).split(',') if h.strip()]
# 旧版昵称 → 项目既定样式；公共主题缓存里仍有旧名重播包，不映射会重新入档
ALIASES = {
    '海岸·快车': '海岸·旅者·Q8B', '星港·回声': '星港·回声·M4X',
    '海岸·新号': '橘色·气泡·T2V', '元宝·试跑': '电波·快门·W9P',
    '测试者·乙': '夜行·游隼·K3D',
}

KEEP = 200         # 权威历史榜保留条数（玩家反复跑单不应把旧成绩挤掉）
LIVE_KEEP = 200    # 同源桥镜像的近期缓存成绩条数
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'leaderboard.json')

# 与前端 MQTT_ENDPOINTS 逐一对应；服务端视角探测，用于剔除已经彻底死掉的节点
RELAYS = [
    {'label': 'EMQX 443', 'url': 'wss://broker.emqx.io:443/mqtt', 'host': 'broker.emqx.io', 'port': 443},
    {'label': 'EMQX 中国 8084', 'url': 'wss://broker-cn.emqx.io:8084/mqtt', 'host': 'broker-cn.emqx.io', 'port': 8084},
    {'label': 'EMQX 中国 443', 'url': 'wss://broker-cn.emqx.io:443/mqtt', 'host': 'broker-cn.emqx.io', 'port': 443},
    {'label': 'EMQX 8084', 'url': 'wss://broker.emqx.io:8084/mqtt', 'host': 'broker.emqx.io', 'port': 8084},
    {'label': 'Eclipse 443', 'url': 'wss://mqtt.eclipseprojects.io:443/mqtt', 'host': 'mqtt.eclipseprojects.io', 'port': 443},
    {'label': 'Mosquitto 8081', 'url': 'wss://test.mosquitto.org:8081/', 'host': 'test.mosquitto.org', 'port': 8081},
    {'label': 'HiveMQ 8884', 'url': 'wss://broker.hivemq.com:8884/mqtt', 'host': 'broker.hivemq.com', 'port': 8884},
    {'label': 'ntfy 443', 'url': 'https://ntfy.sh', 'http': True},
]


def valid(d):
    if not isinstance(d, dict) or d.get('k') != 'score':
        return False
    if d.get('kind') != '计时赛':   # 规则对所有玩家一致：只收 9 门计时赛完赛
        return False
    i, n, t = d.get('id'), d.get('n'), d.get('t')
    if not isinstance(i, str) or not (0 < len(i) <= 32):
        return False
    if not isinstance(n, str) or not (0 < len(n) <= 20):
        return False
    try:
        t = float(t)
    except (TypeError, ValueError):
        return False
    if not (0.5 <= t <= 900):
        return False
    at = d.get('at')
    if isinstance(at, (int, float)):
        now = datetime.datetime.now(datetime.timezone.utc).timestamp() * 1000
        if at > now + 60000 or now - at > 30 * 86400000:
            return False
    return True


def rec(d):
    o = {'id': d['id'], 'n': d['n'], 't': round(float(d['t']), 1),
         'kind': '计时赛',
         'at': d.get('at') or int(datetime.datetime.now(datetime.timezone.utc).timestamp() * 1000)}
    j = d.get('j')
    # 每条完赛的唯一成绩号：让「同一玩家两次跑出相同耗时」各自入档。
    # 旧版成绩/重播包没有 j，仍按 (昵称,耗时) 判重，防 107.0s 反复入档。
    if isinstance(j, str) and 0 < len(j) <= 32:
        o['j'] = j
    return o


def add(store, d):
    """每条完赛独立入档：带唯一成绩号 j 的按 j 区分，同耗时两单互不干扰。
    无 j 的旧包/重播包按 (昵称,耗时) 判重 —— 旧版随机身份与周期回播曾让
    107.0s 反复入档，这条兼容规则必须保留。"""
    o = rec(d) if d.get('k') == 'score' else None
    if o is None:
        return False
    key = (o['id'], o.get('j') or o['t'])
    if key in store:
        # 玩家在榜单里改名后，同成绩号以新昵称重播：只就地更新昵称，
        # 绝不新增一行，也绝不把历史成绩拆成两个名字。
        cur = store[key]
        if cur['n'] != o['n']:
            cur['n'] = o['n']
        return False
    if o.get('j'):
        # 唯一成绩号已存在即重播；不因别人同耗时而误杀
        pass
    else:
        for x in store.values():
            if x['n'] == o['n'] and x['t'] == o['t']:
                return False
    store[key] = o
    return True


def probe_one(r):
    t0 = time.time()
    out = {'label': r['label'], 'url': r['url'], 'ok': False, 'ms': 0}
    try:
        if r.get('http'):
            req = urllib.request.Request(r['url'] + '/v1/health', headers={'User-Agent': 'neon-coast-lb/1.0'})
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                out['ok'] = resp.status == 200
                out['code'] = resp.status
        else:
            with socket.create_connection((r['host'], r['port']), timeout=2.5) as s:
                ctx = ssl.create_default_context()
                with ctx.wrap_socket(s, server_hostname=r['host']) as ts:
                    out['ok'] = True
                    out['tls'] = ts.version()
        out['ms'] = int((time.time() - t0) * 1000)
    except Exception as e:
        out['ms'] = int((time.time() - t0) * 1000)
        out['err'] = type(e).__name__
    return out


def main():
    store = {}
    if os.path.exists(OUT):
        try:
            with open(OUT, encoding='utf-8') as f:
                existing = json.load(f).get('entries', [])
        except Exception:
            existing = []
        # 已入档的历史成绩永久保留（不受 ntfy 缓存窗口影响）
        for e in existing:
            if valid({'k': 'score', **e}):
                add(store, {'k': 'score', **e})

    got = 0
    poll_ok, poll_lines = False, 0
    seen_msgs, rejected = 0, {}
    cache = []           # 同源桥：缓存里的全部合法成绩（按时间倒序）
    topic_stats = {}
    bodies = []
    # 多源拉取：专用归档主题(since=all) + 联机大厅主题(近 30 分钟，避免上万条心跳)
    for host in HOSTS:
        for topic, since in TOPICS:
            url = host + '/' + topic + '/json?poll=1&since=' + since
            key = host.rsplit('/', 1)[-1] + '|' + topic
            try:
                req = urllib.request.Request(url, headers={'User-Agent': 'neon-coast-lb/1.0'})
                with urllib.request.urlopen(req, timeout=25) as r:
                    body = r.read().decode('utf-8', 'replace')
                bodies.append(body)
                poll_ok = True
                topic_stats[key] = len([x for x in body.splitlines() if x.strip()])
                poll_lines += topic_stats[key]
            except Exception as e:
                print('ntfy fetch skipped for', key, ':', e)
                topic_stats[key] = 'error:' + type(e).__name__
    for line in '\n'.join(bodies).splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except Exception:
            rejected['bad_event'] = rejected.get('bad_event', 0) + 1
            continue
        msg = ev.get('message')
        if not isinstance(msg, str) or len(msg) > 4096:
            rejected['no_message'] = rejected.get('no_message', 0) + 1
            continue
        seen_msgs += 1
        try:
            d = json.loads(msg)
        except Exception:
            rejected['bad_json'] = rejected.get('bad_json', 0) + 1
            continue
        if isinstance(d, dict) and isinstance(d.get('n'), str):
            d['n'] = ALIASES.get(d['n'], d['n'])
        if not valid(d):
            k = 'kind' if d.get('kind') != '计时赛' else 'invalid_fields'
            rejected[k] = rejected.get(k, 0) + 1
            continue
        cache.append(rec(d))
        if add(store, d):
            got += 1
        else:
            rejected['duplicate'] = rejected.get('duplicate', 0) + 1
    # 服务端视角的中继连通探测：用于剔除死节点；不代表玩家手机网络可达
    try:
        with ThreadPoolExecutor(max_workers=8) as ex:
            relay = list(ex.map(probe_one, RELAYS))
    except Exception as e:
        print('relay probe skipped:', e)
        relay = []
    relay_ok = sum(1 for r in relay if r['ok'])

    cache.sort(key=lambda o: o.get('at') or 0, reverse=True)
    # 同源桥按 (id,成绩号) 去重：改名前后是同一条成绩，只保留最新昵称
    seen_run, seen_nt, live = {}, set(), []

    def live_add(o):
        if len(live) >= LIVE_KEEP:
            return
        k = (o['n'], o['t'])
        if o.get('j'):
            rk = (o['id'], o['j'])
            if rk in seen_run:
                seen_run[rk]['n'] = o['n']   # 就地更名，不新增行
                return
            seen_run[rk] = o
        else:
            if k in seen_nt or any(x['n'] == o['n'] and x['t'] == o['t'] for x in seen_run.values()):
                return
            seen_nt.add(k)
        live.append(o)

    for o in cache:
        live_add(o)
    # 同源桥补齐权威档：ntfy 缓存是滚动窗口，旧成绩出窗后 live 会缺。
    # 手机即使完全访问不了 ntfy.sh，也应从同源文件拿到完整历史（不只是 entries 那一路）。
    for o in sorted(store.values(), key=lambda x: (x['t'], x.get('at') or 0)):
        live_add(o)

    entries = sorted(store.values(), key=lambda o: (o['t'], o.get('at') or 0))[:KEEP]
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    stamp = now.strftime('%Y-%m-%d %H:%M')
    doc = {'updated': stamp, 'count': len(entries), 'entries': entries,
           'archivist': {'by': 'github-actions', 'topic': TOPIC, 'hosts': HOSTS, 'poll_ok': poll_ok,
                         'poll_lines': poll_lines, 'score_msgs': seen_msgs, 'new_runs': got,
                         'rejected': rejected,
                         'at': now.strftime('%Y-%m-%d %H:%M:%S'), 'topics': topic_stats},
           'bridge': {'at': now.strftime('%Y-%m-%d %H:%M:%S'),
                      'epoch': int(datetime.datetime.now(datetime.timezone.utc).timestamp()),
                      'live_count': len(live), 'relay_ok': relay_ok, 'relay_total': len(relay)},
           'live': live, 'relay': relay}
    text = json.dumps(doc, ensure_ascii=False, indent=2) + '\n'
    old = ''
    if os.path.exists(OUT):
        with open(OUT, encoding='utf-8') as f:
            old = f.read()
    # 只在实质内容变化时提交：否则 5 分钟一次的心跳时间戳会产生 288 次/天推送，
    # 每次都触发 Pages 重新构建，既吵又可能撞上速率限制。
    def sig(x):
        a = x.get('archivist') or {}
        # relay 只比 label/url/ok：探测耗时 ms 每次都会抖动，不能算实质变化
        relay = [{k: r.get(k) for k in ('label', 'url', 'ok')} for r in (x.get('relay') or [])]
        return json.dumps({'entries': x.get('entries'), 'live': x.get('live'),
                           'relay': relay, 'count': x.get('count'),
                           'poll_ok': a.get('poll_ok'), 'score_msgs': a.get('score_msgs'),
                           'rejected': a.get('rejected')},
                          ensure_ascii=False, sort_keys=True)
    try:
        if sig(json.loads(old)) == sig(doc):
            print('no material change, skip commit')
            return
    except Exception:
        pass
    if text == old:
        print('no change, skip commit')
        return
    with open(OUT, 'w', encoding='utf-8') as f:
        f.write(text)
    print('updated entries:', len(entries), 'new runs:', got,
          'ntfy poll ok:', poll_ok, 'lines:', poll_lines,
          'bridge live:', len(live), 'relay ok:', relay_ok, '/', len(relay))
    for e in entries[:10]:
        print(' ', e['n'], e['t'], e['kind'])


if __name__ == '__main__':
    main()
