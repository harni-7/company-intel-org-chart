"""Shared helpers for every collector: one polite HTTP session, raw-file
archiving and a source log, so every record can be traced to where it came from."""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
RAW.mkdir(parents=True, exist_ok=True)
SOURCE_LOG = RAW / "sources.jsonl"

# Generic client name; SEC and Wikimedia ask automated clients to identify themselves.
USER_AGENT = "CompanyIntelStudentProject/1.0 (educational research; python-requests)"
BROWSER_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"

_session = requests.Session()
_last_call: dict[str, float] = {}


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def fetch(url: str, *, browser: bool = False, params: dict | None = None,
          min_interval: float = 1.0, retries: int = 3) -> requests.Response:
    """GET with a per-host rate limit, retries with backoff, and a source-log entry."""
    host = re.sub(r"^https?://([^/]+).*$", r"\1", url)
    wait = min_interval - (time.time() - _last_call.get(host, 0))
    if wait > 0:
        time.sleep(wait)
    headers = {"User-Agent": BROWSER_UA if browser else USER_AGENT}
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            r = _session.get(url, params=params, headers=headers, timeout=30)
            _last_call[host] = time.time()
            if r.status_code in (429, 500, 502, 503, 504):
                raise requests.HTTPError(f"HTTP {r.status_code}")
            r.raise_for_status()
            with SOURCE_LOG.open("a") as f:
                f.write(json.dumps({"url": r.url, "status": r.status_code, "bytes": len(r.content),
                                    "fetched_at": now_iso()}) + "\n")
            return r
        except (requests.RequestException,) as e:
            last_err = e
            time.sleep(2 ** attempt)
    raise RuntimeError(f"Failed to fetch {url}: {last_err}")


def save_raw(name: str, content: str | bytes | dict | list) -> Path:
    """Archive the raw response so the extraction can be re-run and audited offline."""
    path = RAW / name
    if isinstance(content, (dict, list)):
        path.write_text(json.dumps(content, indent=2, ensure_ascii=False))
    elif isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content)
    return path


def next_data(html: str) -> dict:
    """Next.js pages embed their CMS content as JSON in <script id="__NEXT_DATA__">."""
    tag = BeautifulSoup(html, "lxml").find("script", id="__NEXT_DATA__")
    if not tag or not tag.string:
        raise ValueError("No __NEXT_DATA__ block found; page layout may have changed")
    return json.loads(tag.string)


def rich_text(node) -> str:
    """Flatten a Contentful rich-text JSON tree to plain text."""
    if isinstance(node, dict):
        if node.get("nodeType") == "text":
            return node.get("value", "")
        parts = [rich_text(c) for c in node.get("content", [])]
        sep = "\n" if node.get("nodeType") == "document" else ""
        return sep.join(p for p in parts if p)
    if isinstance(node, list):
        return "".join(rich_text(n) for n in node)
    return ""


def rich_links(node) -> list[str]:
    """All hyperlink URIs inside a Contentful rich-text JSON tree."""
    out: list[str] = []
    if isinstance(node, dict):
        uri = node.get("data", {}).get("uri") if isinstance(node.get("data"), dict) else None
        if uri:
            out.append(uri)
        for c in node.get("content", []):
            out.extend(rich_links(c))
    elif isinstance(node, list):
        for n in node:
            out.extend(rich_links(n))
    return out


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False))
