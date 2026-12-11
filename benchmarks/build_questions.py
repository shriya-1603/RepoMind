"""Build the categorized retrieval question sets (run once; outputs are committed).

Categories
  exact       - "where is `name` defined" (answer: the defining file)
  conceptual  - describe what the code does, in your own words
  dependency  - "what calls `name`" (answer: files that call it)
  cross_file  - how something flows across several files (answer: those files)

Conceptual and cross-file questions are written by hand (paths checked against
the clones). Exact and dependency questions are generated from the independent
tree-sitter ground truth (ground_truth_calls.py) with a fixed seed, so their
answers never come from RepoMind.

Relevance: each answer is a path fragment matched against result paths; all
listed fragments are relevant (binary relevance).

  tuned.json   - flask, express, zustand, gson (the 100 original questions +
                 generated + hand-written cross-file). Used while developing.
  heldout.json - click, javapoet, axios. Written before any experiment ran;
                 evaluated once at the end, never used for tuning.

Usage (from benchmarks/.work):  python3 ../build_questions.py
"""
import json, os, random, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from eval_search import Q as ORIGINAL  # the 100 original questions (all hand-written)

TEST_RE = re.compile(r'(^|/)(tests?|__tests__|test|examples?|docs?|benchmarks?|testing)/|_test\.|\.test\.|\.spec\.|Test\.java$')

# Original questions that ask for a named symbol rather than a behaviour
ORIGINAL_EXACT = {"immer middleware", "subscribe with selector", "use store hook in react"}

CROSS_FILE = {
    'flask': [
        ("what happens between receiving a request and calling the view function", ["src/flask/app.py", "src/flask/ctx.py"]),
        ("how do a blueprint's routes get added to the application", ["sansio/blueprints.py", "sansio/app.py", "sansio/scaffold.py"]),
        ("how does `flask run` start the development server from the command line", ["src/flask/cli.py", "src/flask/app.py"]),
        ("how is an exception raised in a view turned into an http response", ["src/flask/app.py", "sansio/app.py", "sansio/scaffold.py"]),
        ("how is the session loaded at the start of a request and saved at the end", ["src/flask/ctx.py", "src/flask/sessions.py", "src/flask/app.py"]),
    ],
    'express': [
        ("how does a request get from the http server to a route handler", ["lib/application.js", "lib/express.js"]),
        ("how does res.render find and render a template", ["lib/response.js", "lib/application.js", "lib/view.js"]),
        ("how are req.ip and req.protocol computed when trust proxy is set", ["lib/request.js", "lib/utils.js", "lib/application.js"]),
        ("how is the app object created with its request and response prototypes", ["lib/express.js", "lib/request.js", "lib/response.js"]),
        ("how does res.json use application settings to format output", ["lib/response.js", "lib/application.js"]),
    ],
    'zustand': [
        ("how does the react hook subscribe to store updates", ["src/react.ts", "src/vanilla.ts"]),
        ("how does persist rehydrate saved state into the store", ["middleware/persist.ts", "src/vanilla.ts"]),
        ("how do middlewares wrap the store's set and get functions", ["middleware/devtools.ts", "middleware/immer.ts", "middleware/combine.ts", "src/vanilla.ts"]),
        ("how does useShallow compare the selected state between renders", ["react/shallow.ts", "vanilla/shallow.ts"]),
        ("how are devtools actions dispatched back into the store", ["middleware/devtools.ts", "middleware/redux.ts"]),
    ],
    'gson': [
        ("how does toJson find the adapter for a type and write the output", ["com/google/gson/Gson.java", "ReflectiveTypeAdapterFactory.java", "stream/JsonWriter.java"]),
        ("how does fromJson read json tokens into the fields of an object", ["com/google/gson/Gson.java", "ReflectiveTypeAdapterFactory.java", "stream/JsonReader.java"]),
        ("how are GsonBuilder settings passed into a Gson instance", ["GsonBuilder.java", "com/google/gson/Gson.java"]),
        ("how does the excluder decide whether to skip a field", ["Excluder.java", "ReflectiveTypeAdapterFactory.java"]),
        ("how are collection instances created during deserialization", ["CollectionTypeAdapterFactory.java", "ConstructorConstructor.java"]),
    ],
}

HELDOUT_HAND = {
    'click': {
        'conceptual': [
            ("define a command line option with a default value", ["src/click/decorators.py", "src/click/core.py"]),
            ("prompt the user for input", ["src/click/termui.py"]),
            ("validate an integer argument within a range", ["src/click/types.py"]),
            ("test a command by invoking it in isolation", ["src/click/testing.py"]),
            ("generate shell completion for bash and zsh", ["src/click/shell_completion.py"]),
        ],
        'cross_file': [
            ("how does a decorated function become a command with its options", ["src/click/decorators.py", "src/click/core.py"]),
            ("how are option values converted to python types when a command runs", ["src/click/core.py", "src/click/types.py"]),
            ("how is help text formatted and printed", ["src/click/core.py", "src/click/formatting.py"]),
            ("how are usage errors shown to the user before exiting", ["src/click/exceptions.py", "src/click/core.py"]),
            ("how does the current context reach a command callback", ["src/click/globals.py", "src/click/core.py", "src/click/decorators.py"]),
        ],
    },
    'javapoet': {
        'conceptual': [
            ("write a generated java file to disk", ["JavaFile.java"]),
            ("build a method with parameters and a return type", ["MethodSpec.java"]),
            ("represent a generic type with type arguments", ["ParameterizedTypeName.java"]),
            ("avoid name clashes for generated variable names", ["NameAllocator.java"]),
            ("add an annotation with members", ["AnnotationSpec.java"]),
        ],
        'cross_file': [
            ("how is a type spec turned into java source text", ["TypeSpec.java", "CodeWriter.java"]),
            ("how are imports collected and emitted for a java file", ["JavaFile.java", "CodeWriter.java", "ClassName.java"]),
            ("how are $T and $S placeholders in code blocks formatted", ["CodeBlock.java", "CodeWriter.java"]),
            ("how are long lines wrapped in generated code", ["LineWrapper.java", "CodeWriter.java"]),
            ("how is a TypeMirror converted to a TypeName", ["TypeName.java", "ParameterizedTypeName.java", "ArrayTypeName.java"]),
        ],
    },
    'axios': {
        'conceptual': [
            ("set the base url for all requests", ["lib/core/buildFullPath.js", "lib/helpers/combineURLs.js"]),
            ("abort a request with an AbortController signal", ["lib/cancel/", "lib/helpers/composeSignals.js", "lib/adapters/"]),
            ("parse raw response headers into an object", ["lib/helpers/parseHeaders.js", "lib/core/AxiosHeaders.js"]),
            ("limit the upload and download speed", ["lib/adapters/http.js", "lib/helpers/throttle.js", "lib/helpers/AxiosTransformStream.js"]),
            ("check whether a value is an axios error", ["lib/helpers/isAxiosError.js", "lib/core/AxiosError.js"]),
        ],
        'cross_file': [
            ("how does a request pass through interceptors to the adapter", ["lib/core/Axios.js", "lib/core/dispatchRequest.js", "lib/core/InterceptorManager.js"]),
            ("how is the adapter chosen for the browser versus node", ["lib/adapters/adapters.js", "lib/defaults/index.js"]),
            ("how does a failed status code become a rejected promise", ["lib/core/settle.js", "lib/core/AxiosError.js"]),
            ("how is a request config merged with the defaults", ["lib/core/mergeConfig.js", "lib/core/Axios.js", "lib/defaults/index.js"]),
            ("how is form data serialized for a post request", ["lib/helpers/toFormData.js", "lib/defaults/index.js"]),
        ],
    },
}


def tracked(repo):
    return set(subprocess.run(['git', '-C', repo, 'ls-files'], capture_output=True, text=True).stdout.split('\n'))


def check_paths(repo, answers):
    files = tracked(repo)
    for frag in answers:
        assert any(frag in f for f in files), f'{repo}: no file matches {frag!r}'


def generated(k, n_exact, n_dep, seed=7):
    gt = json.load(open(f'gtc_{k}.json'))
    defs, calls = gt['defs'], gt['calls']
    callers = {}
    for f, caller, callee, *_ in calls:
        callers.setdefault(callee, set()).add(f)
    names = sorted(n for n, fs in defs.items()
                   if len(fs) == 1 and len(n) >= 6 and not n.startswith('_') and not TEST_RE.search(fs[0]))
    rng = random.Random(seed)
    rng.shuffle(names)
    exact = [(f"where is `{n}` defined", [defs[n][0]]) for n in names[:n_exact]]
    dep = []
    for n in names[n_exact:]:
        files = sorted(f for f in callers.get(n, ()) if f != defs[n][0])  # test callers are real callers
        if 2 <= len(files) <= 8:
            dep.append((f"what calls `{n}`", files))
        if len(dep) == n_dep:
            break
    return exact, dep


def rows(repo, category, items, source):
    return [{"id": f"{repo}-{category}-{i + 1}", "repo": repo, "category": category, "query": q,
             "relevant": rel, "source": source} for i, (q, rel) in enumerate(items)]


def main():
    tuned = []
    for k in ['flask', 'express', 'zustand', 'gson']:
        orig = ORIGINAL[k]
        tuned += rows(k, 'exact', [x for x in orig if x[0] in ORIGINAL_EXACT], 'original')
        tuned += rows(k, 'conceptual', [x for x in orig if x[0] not in ORIGINAL_EXACT], 'original')
        ex, dep = generated(k, 6, 6)
        tuned += [dict(r, id=r['id'] + 'g') for r in rows(k, 'exact', ex, 'generated')]
        tuned += rows(k, 'dependency', dep, 'generated')
        check_paths(f'gt/{k}', [f for _, rel in CROSS_FILE[k] for f in rel])
        tuned += rows(k, 'cross_file', CROSS_FILE[k], 'hand')
    held = []
    for k, cats in HELDOUT_HAND.items():
        for cat, items in cats.items():
            check_paths(f'gt/{k}', [f for _, rel in items for f in rel])
            held += rows(k, cat, items, 'hand')
        ex, dep = generated(k, 5, 5)
        held += rows(k, 'exact', ex, 'generated') + rows(k, 'dependency', dep, 'generated')
    out = os.path.join(HERE, 'questions')
    os.makedirs(out, exist_ok=True)
    for name, data in [('tuned', tuned), ('heldout', held)]:
        json.dump(data, open(os.path.join(out, f'{name}.json'), 'w'), indent=1)
        counts = {}
        for r in data:
            counts[(r['repo'], r['category'])] = counts.get((r['repo'], r['category']), 0) + 1
        print(name, len(data), counts)


if __name__ == '__main__':
    main()
