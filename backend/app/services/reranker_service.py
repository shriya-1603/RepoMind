"""Local reranking with Qwen3-Reranker-0.6B.

The model is a causal LM that answers "yes"/"no" to whether a document fits
the query; the relevance score is P("yes") at the final position, following
the model card's prompt format. Loaded lazily, released with the embedders.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import List

logger = logging.getLogger(__name__)

MODEL_ID = os.environ.get("REPOMIND_RERANKER_MODEL", "Qwen/Qwen3-Reranker-0.6B")
INSTRUCTION = "Given a developer's question about a code repository, judge whether this code helps answer it"
MAX_LEN = int(os.environ.get("REPOMIND_RERANK_MAX_TOKENS", 512))

_PREFIX = ("<|im_start|>system\nJudge whether the Document meets the requirements based on the Query and the "
           "Instruct provided. Note that the answer can only be \"yes\" or \"no\".<|im_end|>\n<|im_start|>user\n")
_SUFFIX = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"

_lock = threading.Lock()
_state = {}


def _load():
    with _lock:
        if "model" not in _state:
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer
            t = time.time()
            tok = AutoTokenizer.from_pretrained(MODEL_ID, padding_side="left")
            dev = "mps" if torch.backends.mps.is_available() else "cpu"
            model = AutoModelForCausalLM.from_pretrained(MODEL_ID, torch_dtype=torch.float16 if dev != "cpu" else torch.float32).to(dev).eval()
            _state.update(model=model, tok=tok, dev=dev,
                          yes=tok.convert_tokens_to_ids("yes"), no=tok.convert_tokens_to_ids("no"),
                          prefix=tok.encode(_PREFIX, add_special_tokens=False),
                          suffix=tok.encode(_SUFFIX, add_special_tokens=False))
            logger.info("[reranker] loaded %s on %s in %.1fs", MODEL_ID, dev, time.time() - t)
        _state["last_used"] = time.time()
        return _state


def release() -> None:
    with _lock:
        _state.clear()


def score(query: str, documents: List[str], batch: int = 4) -> List[float]:
    """Relevance in [0, 1] for each document."""
    import torch
    s = _load()
    tok, model = s["tok"], s["model"]
    out: List[float] = []
    budget = MAX_LEN - len(s["prefix"]) - len(s["suffix"])
    for i in range(0, len(documents), batch):
        pairs = [f"<Instruct>: {INSTRUCTION}\n<Query>: {query}\n<Document>: {d}" for d in documents[i:i + batch]]
        enc = tok(pairs, padding=False, truncation=True, max_length=budget, add_special_tokens=False)
        ids = [s["prefix"] + x + s["suffix"] for x in enc["input_ids"]]
        padded = tok.pad({"input_ids": ids}, padding=True, return_tensors="pt").to(s["dev"])
        with torch.no_grad():
            logits = model(**padded).logits[:, -1, :]
        pair = torch.stack([logits[:, s["no"]], logits[:, s["yes"]]], dim=1).float()
        out += torch.softmax(pair, dim=1)[:, 1].tolist()
        del padded, logits
    if s["dev"] == "mps":
        torch.mps.empty_cache()   # the allocator otherwise keeps GBs of activations on a 16 GB Mac
    return out
