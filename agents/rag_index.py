"""Create / refresh the Azure AI Search index for the hospital knowledge base (hybrid: BM25 + vectors).
Usage:  python -m agents.rag_index        (needs SEARCH_ENDPOINT, SEARCH_API_KEY; AOAI_* for embeddings)
The knowledge base is synthetic policy text only - no patient data is ever indexed."""
import sys

import httpx

from agents import llm
from agents.rag import SEARCH_ENDPOINT, SEARCH_INDEX, SEARCH_KEY, load_chunks

API = "2024-07-01"
DIMS = 1536  # text-embedding-3-small


def main():
    if not (SEARCH_ENDPOINT and SEARCH_KEY):
        sys.exit("Set SEARCH_ENDPOINT and SEARCH_API_KEY (in .env or the environment) first.")
    h = {"api-key": SEARCH_KEY, "content-type": "application/json"}
    chunks = load_chunks()
    vectors = llm.embed([f"{c['title']} - {c['section']}: {c['content']}" for c in chunks])
    fields = [
        {"name": "id", "type": "Edm.String", "key": True, "filterable": True},
        {"name": "doc", "type": "Edm.String", "filterable": True, "facetable": True},
        {"name": "title", "type": "Edm.String", "searchable": True},
        {"name": "section", "type": "Edm.String", "searchable": True},
        {"name": "content", "type": "Edm.String", "searchable": True, "analyzer": "en.microsoft"},
        {"name": "source", "type": "Edm.String", "filterable": True},
    ]
    index = {"name": SEARCH_INDEX, "fields": fields}
    if vectors:
        fields.append({"name": "embedding", "type": "Collection(Edm.Single)", "searchable": True, "retrievable": False,
                       "dimensions": len(vectors[0]) or DIMS, "vectorSearchProfile": "hnsw-profile"})
        index["vectorSearch"] = {"algorithms": [{"name": "hnsw", "kind": "hnsw"}],
                                 "profiles": [{"name": "hnsw-profile", "algorithm": "hnsw"}]}
    else:
        print("No embeddings (AOAI not configured) - creating a keyword-only index.")
    r = httpx.put(f"{SEARCH_ENDPOINT}/indexes/{SEARCH_INDEX}?api-version={API}", json=index, headers=h, timeout=30)
    r.raise_for_status()
    docs = [dict(c, **({"embedding": vectors[i]} if vectors else {}), **{"@search.action": "mergeOrUpload"}) for i, c in enumerate(chunks)]
    r = httpx.post(f"{SEARCH_ENDPOINT}/indexes/{SEARCH_INDEX}/docs/index?api-version={API}", json={"value": docs}, headers=h, timeout=60)
    r.raise_for_status()
    print(f"Indexed {len(docs)} chunks into '{SEARCH_INDEX}' ({'hybrid' if vectors else 'keyword'}).")


if __name__ == "__main__":
    main()
