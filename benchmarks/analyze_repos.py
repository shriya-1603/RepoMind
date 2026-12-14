"""Analyze the benchmark repos through the running RepoMind API; writes ids.json {name: analysis_id}.

Set REPOMIND_TOKEN to a signed-in user's token to get the higher per-user rate limit."""
import json, os, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
API = __import__('os').environ.get('REPOMIND_API', 'http://localhost:8000')

TOKEN = os.environ.get('REPOMIND_TOKEN', '')
REPOS = {'flask': 'pallets/flask', 'express': 'expressjs/express', 'zustand': 'pmndrs/zustand', 'gson': 'google/gson',
         # held-out repos, only used by eval_search_holdout.py
         'requests': 'psf/requests', 'axios': 'axios/axios', 'click': 'pallets/click', 'javapoet': 'square/javapoet'}
only = sys.argv[1:] or list(REPOS)


def run(k):
    t = time.time()
    req = urllib.request.Request(f'{API}/analyze-repo', method='POST',
                                 data=json.dumps({'repo_url': f'https://github.com/{REPOS[k]}'}).encode(),
                                 headers={'content-type': 'application/json', **({'authorization': f'Bearer {TOKEN}'} if TOKEN else {})})
    d = json.load(urllib.request.urlopen(req, timeout=900))
    return k, d['id'], round(time.time() - t, 1), d.get('metrics', {})


ids = json.load(open('ids.json')) if os.path.exists('ids.json') else {}
with ThreadPoolExecutor(4) as ex:
    for k, aid, secs, m in ex.map(run, only):
        ids[k] = aid
        print(k, aid, f'{secs}s', 'files', m.get('filesParsed'), 'nodes', m.get('nodesWritten'), 'rels', m.get('relationshipsWritten'))
json.dump(ids, open('ids.json', 'w'))
print(ids)
