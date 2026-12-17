"""RAG over the hospital knowledge base. Azure AI Search (hybrid text + vector) when configured,
otherwise a local BM25 index over data/kb. Every passage carries a citation (document#section)."""
import math
import re
import time
from collections import Counter

import httpx

from common import config
from common.telemetry import metrics, span

from . import llm

KB_DIR = config.ROOT / "data" / "kb"
SEARCH_ENDPOINT = config.env("SEARCH_ENDPOINT")
SEARCH_KEY = config.env("SEARCH_API_KEY")
SEARCH_INDEX = config.env("SEARCH_INDEX", "hospital-kb")
_STOP = set("the a an and or of to in for is are be with on at by from as it this that your you we our can not no".split())


def _tok(t: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", t.lower()) if w not in _STOP and len(w) > 1]


def load_chunks() -> list[dict]:
    chunks = []
    for f in sorted(KB_DIR.glob("*.md")):
        title, section, buf = f.stem, None, []
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.startswith("# "):
                title = line[2:].strip()
            elif line.startswith("## "):
                if section and buf:
                    chunks.append({"id": f"{f.stem}-{len(chunks)}", "doc": f.stem, "title": title, "section": section,
                                   "content": " ".join(buf).strip(), "source": f"{f.name}#{section}"})
                section, buf = line[3:].strip(), []
            elif line.strip():
                buf.append(line.strip())
        if section and buf:
            chunks.append({"id": f"{f.stem}-{len(chunks)}", "doc": f.stem, "title": title, "section": section,
                           "content": " ".join(buf).strip(), "source": f"{f.name}#{section}"})
    return chunks


CHUNKS = load_chunks()
_DOCS = [Counter(_tok(c["section"] + " " + c["section"] + " " + c["content"])) for c in CHUNKS]
_DF = Counter(w for d in _DOCS for w in d)
_AVG = sum(sum(d.values()) for d in _DOCS) / max(1, len(_DOCS))


def _bm25(query: str, k: int, docs: list[str] | None) -> list[dict]:
    q = _tok(query)
    scores = []
    for i, d in enumerate(_DOCS):
        if docs and CHUNKS[i]["doc"] not in docs:
            continue
        ln = sum(d.values())
        s = 0.0
        for w in q:
            if w in d:
                idf = math.log(1 + (len(_DOCS) - _DF[w] + 0.5) / (_DF[w] + 0.5))
                s += idf * d[w] * 2.2 / (d[w] + 1.2 * (0.25 + 0.75 * ln / _AVG))
        if s > 0:
            scores.append((s, i))
    scores.sort(reverse=True)
    return [dict(CHUNKS[i], score=round(s, 2)) for s, i in scores[:k]]


def _azure_search(query: str, k: int, docs: list[str] | None) -> list[dict] | None:
    body = {"search": query, "top": k, "select": "id,doc,title,section,content,source"}
    vec = llm.embed([query])
    if vec:
        body["vectorQueries"] = [{"kind": "vector", "vector": vec[0], "fields": "embedding", "k": k}]
    if docs:
        body["filter"] = " or ".join(f"doc eq '{d}'" for d in docs)
    try:
        r = httpx.post(f"{SEARCH_ENDPOINT}/indexes/{SEARCH_INDEX}/docs/search?api-version=2024-07-01",
                       json=body, headers={"api-key": SEARCH_KEY}, timeout=8)
        r.raise_for_status()
        return [dict(v, score=round(v.get("@search.score", 0), 3)) for v in r.json()["value"]]
    except Exception:
        metrics.inc("sh.rag.errors", index=SEARCH_INDEX)
        return None


def retrieve(query: str, k: int = 3, docs: list[str] | None = None) -> list[dict]:
    t0 = time.perf_counter()
    index = "azure-ai-search" if SEARCH_ENDPOINT and SEARCH_KEY else "local-bm25"
    with span("rag.retrieve", index=index, k=k) as sp:
        hits = _azure_search(query, k, docs) if index == "azure-ai-search" else None
        if hits is None:
            hits = _bm25(query, k, docs)
        ms = (time.perf_counter() - t0) * 1000
        if sp is not None:
            sp.set_attribute("hits", len(hits))
            sp.set_attribute("latency_ms", round(ms, 1))
    metrics.observe("sh.rag.latency_ms", ms, index=index)
    metrics.inc("sh.rag.queries", index=index, result="hit" if hits else "empty")
    return hits
