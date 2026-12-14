#!/usr/bin/env python3
"""聚合全服跑单成绩 → 权威历史榜 leaderboard.json

数据源：ntfy.sh 公共主题 neoncoast-v3-lb 的缓存消息（前端每次完赛 POST 一份）。
存档：本仓库 leaderboard.json，永久累积；每人只留最快一单，按耗时升序。
运行：GitHub Actions 每 5 分钟一次，无新增成绩则不提交。
"""
import json, urllib.request, datetime, os

TOPIC = os.environ.get('LB_TOPIC', 'neoncoast-v3-lb')
HOST = os.environ.get('LB_NTFY_HOST', 'https://ntfy.sh')
KEEP = 50
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'leaderboard.json')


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
    return {'id': d['id'], 'n': d['n'], 't': round(float(d['t']), 1),
            'kind': '计时赛',
            'at': d.get('at') or int(datetime.datetime.now(datetime.timezone.utc).timestamp() * 1000)}


def better(a, b):
    return b is None or float(a['t']) < float(b['t'])


def main():
    best = {}
    existing = []
    if os.path.exists(OUT):
        try:
            with open(OUT, encoding='utf-8') as f:
                existing = json.load(f).get('entries', [])
        except Exception:
            pass
    for e in existing:  # 已入档的历史成绩永久保留（不受 ntfy 缓存窗口影响）
        if valid({'k': 'score', **e}) and better(e, best.get(e['id'])):
            best[e['id']] = rec({'k': 'score', **e})

    url = HOST + '/' + TOPIC + '/json?poll=1&since=all'
    got = 0
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'neon-coast-lb/1.0'})
        with urllib.request.urlopen(req, timeout=25) as r:
            body = r.read().decode('utf-8', 'replace')
        for line in body.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except Exception:
                continue
            msg = ev.get('message')
            if not isinstance(msg, str) or len(msg) > 4096:
                continue
            try:
                d = json.loads(msg)
            except Exception:
                continue
            if valid(d) and better(d, best.get(d['id'])):
                best[d['id']] = rec(d)
                got += 1
    except Exception as e:
        print('ntfy fetch skipped:', e)

    # 迁移期去重：旧会话存档条（legacy_ 前缀）若已有同昵称同耗时的新身份成绩，淘汰旧条
    for o in list(best.values()):
        if str(o['id']).startswith('legacy_') and any(
                x['id'] != o['id'] and x['n'] == o['n'] for x in best.values()):
            best.pop(o['id'], None)
    # 同名同耗时去重：旧版随机身份把同一单以不同 id 反复入档，收敛为一条
    seen, uniq = set(), {}
    for o in sorted(best.values(), key=lambda o: (o['t'], o.get('at') or 0)):
        key = (o['n'], o['t'])
        if key in seen:
            continue
        seen.add(key)
        uniq[o['id']] = o
    best = uniq
    entries = sorted(best.values(), key=lambda o: o['t'])[:KEEP]
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    doc = {'updated': now.strftime('%Y-%m-%d %H:%M'), 'count': len(entries), 'entries': entries}
    text = json.dumps(doc, ensure_ascii=False, indent=2) + '\n'
    old = ''
    if os.path.exists(OUT):
        with open(OUT, encoding='utf-8') as f:
            old = f.read()
    if text == old:
        print('no change, skip commit')
        return
    with open(OUT, 'w', encoding='utf-8') as f:
        f.write(text)
    print('updated entries:', len(entries), 'new/improved:', got)
    for e in entries[:10]:
        print(' ', e['n'], e['t'], e['kind'])


if __name__ == '__main__':
    main()
