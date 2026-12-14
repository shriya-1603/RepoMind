"""100-query search benchmark: 25 realistic questions per repo, each with the
file(s) that answer it (checked against the code). Hit = an acceptable file in
the top 3 results (top 1 also reported). The first 10 per repo are the
original audit queries; 11-25 were written before any ranking change."""
import json, sys, urllib.request, urllib.parse
API = __import__('os').environ.get('REPOMIND_API', 'http://localhost:8000')

IDS = json.load(open('ids.json'))
Q = {
 'flask': [
  ("where are url routes registered", ["sansio/scaffold.py", "sansio/app.py"]),
  ("how is the session cookie signed", ["sessions.py"]),
  ("load configuration from environment variables", ["config.py"]),
  ("register an error handler for 404", ["sansio/scaffold.py", "sansio/app.py"]),
  ("render a jinja template", ["templating.py"]),
  ("build a url for an endpoint", ["helpers.py", "src/flask/app.py"]),
  ("send a file to the client", ["helpers.py"]),
  ("return a json response", ["json/__init__.py", "json/provider.py"]),
  ("find the application in the cli", ["cli.py"]),
  ("test client for making requests", ["testing.py"]),
  ("flash a message to the next request", ["helpers.py"]),
  ("abort with an http error code", ["helpers.py"]),
  ("redirect to another page", ["helpers.py"]),
  ("register a blueprint on the app", ["blueprints.py"]),
  ("run the development server", ["src/flask/app.py", "cli.py"]),
  ("push and pop the request context", ["ctx.py"]),
  ("tear down the application context", ["ctx.py", "src/flask/app.py"]),
  ("load config from a python file", ["config.py"]),
  ("serve static files", ["src/flask/app.py", "helpers.py", "sansio/scaffold.py", "blueprints.py"]),
  ("run code before each request", ["sansio/scaffold.py", "src/flask/app.py"]),
  ("signal sent when a template is rendered", ["signals.py", "templating.py"]),
  ("class based views with http methods", ["views.py"]),
  ("configure logging for the app", ["logging.py"]),
  ("stream a response from a generator", ["helpers.py"]),
  ("secret key used to sign sessions", ["sessions.py", "sansio/app.py"]),
 ],
 'express': [
  ("set a response header", ["lib/response.js"]),
  ("redirect the user to another url", ["lib/response.js"]),
  ("parse the query string", ["lib/utils.js", "lib/request.js", "lib/application.js"]),
  ("send a json response", ["lib/response.js"]),
  ("render a view template", ["lib/application.js", "lib/view.js", "lib/response.js"]),
  ("serve static files", ["lib/express.js"]),
  ("set a cookie", ["lib/response.js"]),
  ("content negotiation accepts header", ["lib/request.js", "lib/response.js"]),
  ("create an express application", ["lib/express.js"]),
  ("get the client ip address", ["lib/request.js"]),
  ("clear a cookie", ["lib/response.js"]),
  ("send a file as a download attachment", ["lib/response.js"]),
  ("respond with jsonp callback", ["lib/response.js"]),
  ("check if the request is an ajax xhr request", ["lib/request.js"]),
  ("get the request hostname", ["lib/request.js"]),
  ("mount a sub application or middleware", ["lib/application.js"]),
  ("enable or disable an application setting", ["lib/application.js"]),
  ("trust proxy configuration", ["lib/utils.js", "lib/request.js", "lib/application.js"]),
  ("generate an etag for the response body", ["lib/utils.js", "lib/response.js"]),
  ("is the cached response still fresh", ["lib/request.js"]),
  ("set the content type of the response", ["lib/response.js"]),
  ("start the server listening on a port", ["lib/application.js"]),
  ("respond differently based on the accept header", ["lib/response.js"]),
  ("look up the view file path", ["lib/view.js"]),
  ("send an http status code", ["lib/response.js"]),
 ],
 'zustand': [
  ("persist store to localStorage", ["middleware/persist.ts"]),
  ("create a store", ["src/vanilla.ts", "src/react.ts"]),
  ("redux devtools integration", ["middleware/devtools.ts"]),
  ("shallow equality compare", ["shallow.ts"]),
  ("immer middleware", ["middleware/immer.ts"]),
  ("subscribe with selector", ["middleware/subscribeWithSelector.ts"]),
  ("use store hook in react", ["src/react.ts"]),
  ("combine state slices", ["middleware/combine.ts"]),
  ("redux style reducer dispatch", ["middleware/redux.ts"]),
  ("json storage serialization", ["middleware/persist.ts"]),
  ("rehydrate persisted state", ["middleware/persist.ts"]),
  ("migrate persisted state to a new version", ["middleware/persist.ts"]),
  ("set state and notify listeners", ["src/vanilla.ts"]),
  ("custom equality function for a selector", ["src/traditional.ts"]),
  ("react hook for shallow selection", ["react/shallow.ts"]),
  ("clear the persisted storage", ["middleware/persist.ts"]),
  ("name actions shown in devtools", ["middleware/devtools.ts"]),
  ("get the initial state of the store", ["src/vanilla.ts"]),
  ("store api type definitions", ["src/vanilla.ts"]),
  ("compare maps and sets shallowly", ["vanilla/shallow.ts"]),
  ("skip hydration on startup", ["middleware/persist.ts"]),
  ("persist only part of the state", ["middleware/persist.ts"]),
  ("use sync external store in react", ["src/react.ts", "src/traditional.ts"]),
  ("middleware mutator types", ["src/vanilla.ts", "src/middleware"]),
  ("connect to the devtools extension", ["middleware/devtools.ts"]),
 ],
 'gson': [
  ("convert object to json string", ["com/google/gson/Gson.java"]),
  ("parse json string into object", ["com/google/gson/Gson.java"]),
  ("register a custom type adapter", ["com/google/gson/GsonBuilder.java"]),
  ("pretty print json output", ["GsonBuilder.java", "FormattingStyle.java"]),
  ("streaming json token reader", ["stream/JsonReader.java"]),
  ("serialize null values", ["GsonBuilder.java"]),
  ("field naming policy snake case", ["FieldNamingPolicy.java"]),
  ("exclude fields from serialization", ["Excluder.java", "ExclusionStrategy.java", "Expose.java", "GsonBuilder.java"]),
  ("lenient json parsing", ["JsonReader.java", "Strictness.java"]),
  ("date serialization format", ["DefaultDateTypeAdapter.java", "DateTypeAdapter.java", "GsonBuilder.java"]),
  ("write json to an output stream", ["stream/JsonWriter.java"]),
  ("get a property from a json object", ["JsonObject.java"]),
  ("add an element to a json array", ["JsonArray.java"]),
  ("capture a generic type with a type token", ["reflect/TypeToken.java"]),
  ("annotation to rename a serialized field", ["SerializedName.java"]),
  ("version since and until annotations", ["Since.java", "Until.java", "Excluder.java"]),
  ("create instances of classes without a no args constructor", ["InstanceCreator.java", "ConstructorConstructor.java", "UnsafeAllocator.java"]),
  ("bind object fields using reflection", ["ReflectiveTypeAdapterFactory.java"]),
  ("serialize enum constants", ["EnumTypeAdapter.java", "TypeAdapters.java"]),
  ("policy for parsing json numbers", ["ToNumberPolicy.java", "ToNumberStrategy.java"]),
  ("deserialize a collection", ["CollectionTypeAdapterFactory.java"]),
  ("serialize maps with complex keys", ["MapTypeAdapterFactory.java", "GsonBuilder.java"]),
  ("json element tree types", ["JsonElement.java"]),
  ("parse json into a tree", ["JsonParser.java"]),
  ("disable html escaping", ["GsonBuilder.java", "JsonWriter.java"]),
 ],
}


def run(only=None):
    tot = h3 = h1 = 0
    per = {}
    for k, qs in Q.items():
        if only and k not in only:
            continue
        a = b = 0
        for q, ok in qs:
            url = f'{API}/semantic-search-real/{IDS[k]}?top_k=10&' + (f"mode={__import__('os').environ['REPOMIND_SEARCH_MODE_EVAL']}&" if __import__('os').environ.get('REPOMIND_SEARCH_MODE_EVAL') else '') + 'query=' + urllib.parse.quote(q)
            d = json.load(urllib.request.urlopen(url, timeout=60))
            top = [(r.get('filePath') or '', r.get('name')) for r in d.get('results', [])[:3]]
            good = [any(o in fp for o in ok) for fp, _ in top]
            a += any(good); b += bool(good[:1] == [True])
            if '-v' in sys.argv and not any(good):
                print(f'  MISS {k}: {q!r} -> {[(fp.split("/")[-1], n) for fp, n in top]}')
        per[k] = (a, b, len(qs))
        tot += len(qs); h3 += a; h1 += b
    for k, (a, b, n) in per.items():
        print(f'{k:8} top3 {a}/{n}  top1 {b}/{n}')
    print(f'TOTAL top3 {h3}/{tot} = {100*h3/tot:.0f}%   top1 {h1}/{tot} = {100*h1/tot:.0f}%')


if __name__ == '__main__':
    run([a for a in sys.argv[1:] if not a.startswith('-')] or None)
