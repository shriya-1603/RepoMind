"""Commit History accuracy vs. git itself (all commits, every page)."""
import json, subprocess, sys, urllib.request
API = __import__('os').environ.get('REPOMIND_API', 'http://localhost:8000')

IDS = json.load(open('ids.json'))


def git(repo, *a):
    return subprocess.run(['git', '-C', repo, *a], capture_output=True, text=True).stdout


def fetch_all(aid):
    out, off = [], 0
    while True:
        d = json.load(urllib.request.urlopen(f'{API}/repositories/{aid}/commits?limit=200&offset={off}'))
        out += d['commits']; off += len(d['commits'])
        if not d.get('has_more') or not d['commits']:
            return out, d['total']


for k in sys.argv[1:] or ['flask', 'express', 'zustand', 'gson']:
    repo = f'gt/{k}'
    commits, total = fetch_all(IDS[k])
    log = [l.split('\x1f') for l in git(repo, 'log', '--format=%H\x1f%aN\x1f%aI\x1f%s').splitlines()]
    hashes = [c['hash'] for c in commits]
    order_ok = hashes == [l[0] for l in log]
    meta_ok = sum(1 for c, l in zip(commits, log) if c['hash'] == l[0] and c['author_name'] == l[1]
                  and c['timestamp'] == l[2] and c['message'] == l[3])
    # per-file stats for the newest 100, merges diffed against the first parent
    raw = git(repo, 'log', '-100', '--no-renames', '--diff-merges=first-parent', '--format=@@%H', '--numstat')
    truth, cur = {}, None
    for line in raw.splitlines():
        if line.startswith('@@'):
            cur = line[2:]; truth[cur] = {}
        elif line.strip() and cur:
            i, d, p = line.split('\t')
            truth[cur][p] = (int(i) if i.isdigit() else 0, int(d) if d.isdigit() else 0)
    stats_ok = files_ok = dup = 0
    for c in commits[:100]:
        t = truth.get(c['hash'], {})
        paths = [f['path'] for f in c['changed_files']]
        dup += len(paths) != len(set(paths))
        files_ok += set(paths) == set(t)
        stats_ok += (c['insertions'], c['deletions']) == (sum(v[0] for v in t.values()), sum(v[1] for v in t.values()))
    merges = [c for c in commits[:100] if c.get('is_merge')]
    merges_with_files = sum(1 for c in merges if c['changed_files'] or not truth.get(c['hash']))
    print(f"{k:8} total {total} (git {len(log)}) | order==git log {order_ok} | metadata exact {meta_ok}/{len(log)} | "
          f"newest 100: files exact {files_ok}/100, +/- exact {stats_ok}/100, duplicated lists {dup}, merges with diff {merges_with_files}/{len(merges)}")
