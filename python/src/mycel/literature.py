"""Saves a search of Europe PMC, for literature-finder to read. Solvers have no network."""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from pathlib import Path

SEARCH = "https://www.ebi.ac.uk/europepmc/webservices/rest/search?"
MAX_BYTES = 50 << 20


def _get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "mycel"})
    with urllib.request.urlopen(request, timeout=60) as reply:
        body = reply.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError(f"the answer is larger than {MAX_BYTES >> 20} MB. Ask for fewer papers")
    return body


def search(words: str, limit: int, get=_get) -> dict:
    """The papers that fit best, as Europe PMC gives them. `words` may use its search language."""
    if not words.strip() or not 1 <= limit <= 1000:
        raise ValueError("give some words, and a limit from 1 to 1000")
    found = json.loads(get(SEARCH + urllib.parse.urlencode({"query": words, "format": "json", "resultType": "core", "pageSize": limit})))
    papers = found["resultList"]["result"]
    keep = ("id", "source", "doi", "title", "authorString", "pubYear", "abstractText")
    return {"query": words, "hitCount": found["hitCount"], "resultList": {"result": [{k: p[k] for k in keep if k in p} for p in papers]}}


def save(words: str, limit: int, to: Path) -> tuple[int, int]:
    """Writes the search to a file, and gives the number of papers saved and found."""
    if to.exists():
        raise ValueError(f"{to} exists already")
    found = search(words, limit)
    to.write_text(json.dumps(found, indent=1, ensure_ascii=False) + "\n", "utf-8")
    return len(found["resultList"]["result"]), found["hitCount"]
