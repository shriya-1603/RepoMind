"""Held-out search check: repos and queries never used while tuning the ranker."""
import json, sys, urllib.request, urllib.parse
API = __import__('os').environ.get('REPOMIND_API', 'http://localhost:8000')
IDS = json.load(open('ids.json'))
Q = {
 'requests': [
  ("send a get request", ["api.py", "sessions.py"]),
  ("set a timeout for requests", ["adapters.py", "sessions.py", "api.py"]),
  ("retry failed connections", ["adapters.py"]),
  ("basic authentication with username and password", ["auth.py"]),
  ("persist cookies across requests", ["sessions.py", "cookies.py"]),
  ("follow redirects", ["sessions.py"]),
  ("raise an error for bad status codes", ["models.py"]),
  ("parse the json body of a response", ["models.py"]),
  ("stream a large download in chunks", ["models.py"]),
  ("configure proxies from environment variables", ["utils.py", "sessions.py"]),
  ("verify ssl certificates", ["adapters.py", "sessions.py"]),
  ("encode form data and files for upload", ["models.py"]),
  ("case insensitive headers dictionary", ["structures.py"]),
  ("detect the response text encoding", ["models.py", "utils.py"]),
  ("mount a transport adapter for a url prefix", ["sessions.py"]),
 ],
 'axios': [
  ("cancel a request", ["lib/cancel/"]),
  ("intercept requests before they are sent", ["InterceptorManager.js", "lib/core/Axios.js"]),
  ("set default headers", ["lib/defaults/", "AxiosHeaders.js"]),
  ("transform response data", ["transformData.js", "lib/defaults/"]),
  ("handle request timeout", ["lib/adapters/xhr.js", "lib/adapters/http.js", "lib/adapters/fetch.js"]),
  ("build the full url from the base url", ["buildFullPath.js", "combineURLs.js"]),
  ("serialize query parameters", ["buildURL.js", "AxiosURLSearchParams.js", "toFormData.js"]),
  ("create an instance with custom config", ["lib/axios.js"]),
  ("merge two config objects", ["mergeConfig.js"]),
  ("validate the response status", ["settle.js", "lib/defaults/"]),
  ("upload progress events", ["progressEventReducer.js", "lib/adapters/"]),
  ("convert form data to json", ["formDataToJSON.js"]),
  ("xsrf cookie protection", ["cookies.js", "isURLSameOrigin.js", "resolveConfig.js", "lib/adapters/xhr.js"]),
  ("node http adapter follow redirects", ["lib/adapters/http.js"]),
  ("axios error class with response", ["AxiosError.js"]),
 ],
}
tot = h3 = h1 = 0
for k, qs in Q.items():
    a = b = 0
    for q, ok in qs:
        d = json.load(urllib.request.urlopen(f'{API}/semantic-search-real/{IDS[k]}?top_k=10&' + (f"mode={__import__('os').environ['REPOMIND_SEARCH_MODE_EVAL']}&" if __import__('os').environ.get('REPOMIND_SEARCH_MODE_EVAL') else '') + 'query=' + urllib.parse.quote(q), timeout=60))
        top = [r.get('filePath') or '' for r in d['results'][:3]]
        good = [any(o in fp for o in ok) for fp in top]
        a += any(good); b += good[:1] == [True]
        if not any(good): print(f'  MISS {k}: {q!r} -> {[t.split("/")[-1] for t in top]}')
    print(f'{k:9} top3 {a}/{len(qs)} top1 {b}/{len(qs)}'); tot += len(qs); h3 += a; h1 += b
print(f'HELD-OUT top3 {h3}/{tot} = {100*h3/tot:.0f}%  top1 {h1}/{tot} = {100*h1/tot:.0f}%')
