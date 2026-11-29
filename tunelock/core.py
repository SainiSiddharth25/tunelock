"""A real, deterministic search workload used as our reproducible demo app.

No latency is injected. Both engines execute actual ranking algorithms on the
same synthetic documentation collection. Do not describe this as production data.
"""
from __future__ import annotations
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache
import hashlib
import itertools
import json
import re
from time import perf_counter_ns

FRAMEWORKS = ["react", "django", "flask", "fastapi", "nextjs", "node", "golang", "rust", "postgres", "redis", "docker", "kubernetes", "typescript", "python", "graphql", "svelte", "angular", "vite", "pytorch", "terraform", "linux", "git"]
OPERATIONS = ["authentication", "caching", "pagination", "batch processing", "logging", "rate limiting", "file uploading", "background jobs", "migration", "search indexing", "retry policy", "session management", "monitoring", "configuration", "streaming", "error handling", "authorization", "webhooks", "testing", "notifications"]

@dataclass(frozen=True)
class Document:
    id: str
    title: str

@dataclass(frozen=True)
class SearchConfig:
    key: str
    algorithm: str
    candidate_limit: int
    threshold: float

    @classmethod
    def parse(cls, value):
        if isinstance(value, str):
            try: value = json.loads(value)
            except json.JSONDecodeError as e: raise ValueError("Variant remote-config must be JSON") from e
        if not isinstance(value, dict): raise ValueError("Invalid variant configuration")
        key = value.get("key", "remote")
        algorithm = value.get("algorithm")
        limit = value.get("candidate_limit")
        threshold = value.get("threshold", 0.15)
        if not isinstance(key, str) or len(key) > 64: raise ValueError("Invalid variant key")
        if algorithm not in {"linear", "indexed"}: raise ValueError("Unknown algorithm")
        if isinstance(limit, bool) or not isinstance(limit, int) or not (4 <= limit <= 1000): raise ValueError("candidate_limit out of bounds")
        if isinstance(threshold, bool) or not isinstance(threshold, (float, int)) or not (0 <= threshold <= 1): raise ValueError("threshold out of bounds")
        return cls(key, algorithm, limit, float(threshold))

    def value(self):
        return {"key":self.key,"algorithm":self.algorithm,"candidate_limit":self.candidate_limit,"threshold":self.threshold}

VARIANTS = {
    "baseline": SearchConfig("baseline", "linear", 800, 0.15),
    "evolve_12": SearchConfig("evolve_12", "indexed", 12, 0.15),
    "evolve_48": SearchConfig("evolve_48", "indexed", 48, 0.15),
}

@lru_cache(maxsize=1)
def catalog():
    docs = [Document("guide-%03d"%i, f"{framework.title()} {operation} guide") for i,(framework,operation) in enumerate(itertools.product(FRAMEWORKS, OPERATIONS))]
    return docs

_WORDS = re.compile(r"[a-z0-9]+")
def normalize(text):
    return " ".join(_WORDS.findall(text.lower()))

def grams(text):
    value = "  " + normalize(text) + "  "
    return {value[i:i+3] for i in range(max(0, len(value)-2))}

@lru_cache(maxsize=1)
def index():
    inv = {}
    for d in catalog():
        for gram in grams(d.title): inv.setdefault(gram, set()).add(d.id)
    return inv

@lru_cache(maxsize=1)
def by_id():
    return {d.id:d for d in catalog()}

def _score(query, title):
    q,t = normalize(query), normalize(title)
    ratio = SequenceMatcher(None, q, t).ratio()
    qt,tt = set(q.split()),set(t.split())
    shared = len(qt & tt) / max(1,len(qt))
    return 0.77*ratio + 0.23*shared

def search(query, config: SearchConfig, top_k=3):
    """Two genuinely different candidate selection strategies; shared final reranker."""
    if config.algorithm == "linear":
        candidates = catalog()
    else:
        counts = {}
        for gram in grams(query):
            for doc_id in index().get(gram, ()):
                counts[doc_id] = counts.get(doc_id,0) + 1
        # Candidate selection is intentionally capped by tunable remote config.
        keys = sorted(counts, key=lambda k: (-counts[k], k))[:config.candidate_limit]
        candidates = [by_id()[k] for k in keys]
    scored = [(_score(query, doc.title), doc.id, doc.title) for doc in candidates]
    scored.sort(key=lambda t: (-t[0],t[1]))
    return [{"score":round(s,4),"id":did,"title":title} for s,did,title in scored if s >= config.threshold][:top_k]

def typo(word):
    if len(word) < 5: return word
    i = len(word)//2
    return word[:i-1] + word[i] + word[i-1] + word[i+1:]

@lru_cache(maxsize=1)
def cases():
    """Includes exact, misspelled, and abbreviated input; ground truth is known."""
    out = []
    for i,d in enumerate(catalog()):
        if i % 3 != 0: continue  # fixed sample: 147 docs, each with 3 query types
        parts = d.title.split()
        out.append({"case":f"{d.id}-exact","query":d.title.lower(),"expected":d.id,"kind":"exact"})
        out.append({"case":f"{d.id}-typo","query":" ".join([parts[0],typo(parts[1])] + parts[2:]),"expected":d.id,"kind":"typo"})
        out.append({"case":f"{d.id}-short","query":" ".join(parts[:2]),"expected":d.id,"kind":"short"})
        out.append({"case":f"{d.id}-compressed","query":re.sub("[aeiou]", "", d.title.lower()),"expected":d.id,"kind":"compressed"})
    return out

def evaluate(query, expected, config):
    t0=perf_counter_ns()
    results=search(query, config)
    elapsed_ms=(perf_counter_ns()-t0)/1e6
    hit=expected in {x["id"] for x in results}
    return {"hit":hit,"latency_ms":round(elapsed_ms,4),"results":results}

def case_fingerprint():
    return hashlib.sha256(json.dumps(cases(), sort_keys=True).encode()).hexdigest()[:12]
