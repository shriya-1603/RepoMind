"""Latency and memory of the local models on this machine.

    ../backend/venv311/bin/python -u bench_models.py [reranker|embedder|both]

Reports load time, per-call latency for a realistic query (embedder: one
query; reranker: 30 candidate snippets, batch 8 and 30), the GPU (MPS) memory
PyTorch holds, and the process's peak resident memory.
"""
import os, resource, sys, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'backend'))
from app.core.config import settings  # noqa: F401,E402  (sets HF_HOME)

QUERY = "how is the session cookie signed"
DOC = ("src/flask/sessions.py  function SecureCookieSessionInterface.get_signing_serializer\n"
       "    def get_signing_serializer(self, app):\n        if not app.secret_key:\n            return None\n"
       "        signer_kwargs = dict(key_derivation=self.key_derivation, digest_method=self.digest_method)\n"
       "        return URLSafeTimedSerializer(app.secret_key, salt=self.salt, serializer=self.serializer,\n"
       "                                      signer_kwargs=signer_kwargs)\n") * 3


def mem():
    import torch
    gpu = torch.mps.driver_allocated_memory() / 1e6 if torch.backends.mps.is_available() else 0
    return f"GPU {gpu:.0f} MB, peak RSS {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6:.0f} MB"


def bench_embedder():
    from app.services import embedding_service as es
    t = time.time(); es.get_model(es.default_model()); print(f"embedder load {time.time() - t:.1f}s | {mem()}", flush=True)
    es.encode(es.default_model(), [QUERY], is_query=True)
    t = time.time()
    for _ in range(10):
        es.encode(es.default_model(), [QUERY], is_query=True)
    print(f"embedder query: {(time.time() - t) * 100:.0f} ms each | {mem()}", flush=True)
    t = time.time(); es.encode(es.default_model(), [DOC] * 64)
    print(f"embedder 64 code units: {time.time() - t:.1f}s ({64 / (time.time() - t):.1f}/s) | {mem()}", flush=True)


def bench_reranker():
    from app.services import reranker_service as r
    t = time.time(); r._load(); print(f"reranker load {time.time() - t:.1f}s on {r._state['dev']} | {mem()}", flush=True)
    t = time.time(); r.score(QUERY, [DOC] * 2); print(f"reranker warm-up (2 docs) {time.time() - t:.1f}s", flush=True)
    for n, b in ((20, 4), (20, 8), (10, 4)):
        t = time.time(); r.score(QUERY, [DOC] * n, batch=b)
        print(f"reranker {n} docs, batch {b}: {time.time() - t:.2f}s | {mem()}", flush=True)


if __name__ == '__main__':
    what = sys.argv[1] if len(sys.argv) > 1 else 'both'
    if what in ('embedder', 'both'):
        bench_embedder()
    if what in ('reranker', 'both'):
        bench_reranker()
