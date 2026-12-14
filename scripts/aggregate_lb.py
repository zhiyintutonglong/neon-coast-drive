#!/usr/bin/env python3
"""聚合全服跑单成绩 → 权威历史榜 leaderboard.json

数据源：ntfy.sh 公共主题 neoncoast-v3-lb 的缓存消息（前端每次完赛 POST 一份）。
存档：本仓库 leaderboard.json，永久累积；每条完赛独立上榜（只去掉重播包），按耗时升序。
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


def add(store, d):
    """每条完赛是独立记录；只去掉同一条成绩的重复包（同名+同耗时+同身份）。"""
    o = rec(d) if d.get('k') == 'score' else None
    if o is None:
        return False
    key = (o['id'], o['t'])
    if key in store:
        return False
    # 旧版随机身份把同一次完赛以不同 id 反复入档 → 同名同耗时视为重复，保留最早一条
    for (i, t), x in store.items():
        if t == o['t'] and x['n'] == o['n']:
            return False
    store[key] = o
    return True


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

    url = HOST + '/' + TOPIC + '/json?poll=1&since=all'
    got = 0
    poll_ok, poll_lines = False, 0
    seen_msgs, rejected = 0, {}
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'neon-coast-lb/1.0'})
        with urllib.request.urlopen(req, timeout=25) as r:
            body = r.read().decode('utf-8', 'replace')
        poll_ok = True
        poll_lines = len([x for x in body.splitlines() if x.strip()])
        for line in body.splitlines():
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
            if not valid(d):
                k = 'kind' if d.get('kind') != '计时赛' else 'invalid_fields'
                rejected[k] = rejected.get(k, 0) + 1
                continue
            if add(store, d):
                got += 1
            else:
                rejected['duplicate'] = rejected.get('duplicate', 0) + 1
    except Exception as e:
        print('ntfy fetch skipped:', e)

    entries = sorted(store.values(), key=lambda o: (o['t'], o.get('at') or 0))[:KEEP]
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    doc = {'updated': now.strftime('%Y-%m-%d %H:%M'), 'count': len(entries), 'entries': entries,
           'archivist': {'by': 'github-actions', 'topic': TOPIC, 'poll_ok': poll_ok,
                         'poll_lines': poll_lines, 'score_msgs': seen_msgs, 'new_runs': got,
                         'rejected': rejected,
                         'at': now.strftime('%Y-%m-%d %H:%M:%S')}}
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
    print('updated entries:', len(entries), 'new runs:', got,
          'ntfy poll ok:', poll_ok, 'lines:', poll_lines)
    for e in entries[:10]:
        print(' ', e['n'], e['t'], e['kind'])


if __name__ == '__main__':
    main()
