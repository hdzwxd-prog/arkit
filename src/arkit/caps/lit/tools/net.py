"""HTTP for the literature tools: polite rate limit per host, retries, and record / replay.

Replay makes the whole capability run without a network: a directory holds `index.json`
({key: {"file", "final"}}) plus one file per response. The key is the URL with `mailto` and
`api_key` removed, so recordings never contain the user's address or key.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

UA = "Mozilla/5.0 (compatible; arkit-lit/0.1; research literature tool)"
PRIVATE = ("mailto", "api_key")
# seconds between two calls to the same host (source scripts: arXiv 3 s, Semantic Scholar 1.2 s, publishers 1 s)
GAPS = {"api.openalex.org": 0.2, "export.arxiv.org": 3.0, "arxiv.org": 3.0, "api.semanticscholar.org": 1.2}


class NetError(Exception):
    """A request failed for good (after retries, or a status that retrying cannot cure)."""


def key_of(url: str) -> str:
    u = urllib.parse.urlsplit(url)
    q = [(k, v) for k, v in urllib.parse.parse_qsl(u.query, keep_blank_values=True) if k not in PRIVATE]
    return urllib.parse.urlunsplit((u.scheme, u.netloc.lower(), u.path, urllib.parse.urlencode(sorted(q)), ""))


def atomic_write(path: Path, data: bytes | str) -> None:
    """tmp + fsync + replace; Windows may hold the target for a moment, so replace is retried."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}_{threading.get_ident()}")
    with open(tmp, "wb") as f:
        f.write(data.encode("utf-8") if isinstance(data, str) else data)
        f.flush()
        os.fsync(f.fileno())
    for k in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if k == 19:
                raise
            time.sleep(0.1)


class Net:
    """get(url) -> (final_url, body). One of: live, live + record, replay, or a `fake(url)` function."""

    def __init__(self, *, replay: Path | None = None, record: Path | None = None,
                 fake: Callable[[str], tuple[str, bytes]] | None = None,
                 openalex_gap: float = 0.2, sleep: Callable[[float], None] = time.sleep):
        self.replay, self.record, self.fake, self.sleep = replay, record, fake, sleep
        self.offline = bool(replay or fake)
        self.gaps = dict(GAPS, **{"api.openalex.org": openalex_gap})
        self.calls: dict[str, int] = {}
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()
        self._index = None
        if replay:
            p = Path(replay) / "index.json"
            if not p.is_file():
                raise NetError(f"offline directory has no index.json: {replay}")
            self._index = json.loads(p.read_text(encoding="utf-8"))

    # -- recording --------------------------------------------------------------------------------
    @staticmethod
    def put(directory: Path, url: str, body: bytes, final: str | None = None) -> None:
        """Add one response to a recording directory (used by record mode and by test fixtures)."""
        directory = Path(directory)
        k = key_of(url)
        name = hashlib.sha1(k.encode()).hexdigest()[:16] + ".bin"
        atomic_write(directory / name, body)
        idx_p = directory / "index.json"
        idx = json.loads(idx_p.read_text(encoding="utf-8")) if idx_p.is_file() else {}
        idx[k] = {"file": name, "final": key_of(final or url)}
        atomic_write(idx_p, json.dumps(idx, ensure_ascii=False, indent=1))

    # -- requests ---------------------------------------------------------------------------------
    def _count(self, host: str) -> None:
        with self._lock:
            self.calls[host] = self.calls.get(host, 0) + 1

    def _wait(self, host: str) -> None:
        gap = self.gaps.get(host, 1.0)
        with self._lock:
            now = time.monotonic()
            due = max(now, self._last.get(host, 0.0) + gap)
            self._last[host] = due
        if due > now:
            self.sleep(due - now)

    def get(self, url: str, *, tries: int = 1, timeout: int = 90) -> tuple[str, bytes]:
        host = urllib.parse.urlsplit(url).netloc.lower()
        if self.fake:
            self._count(host)
            return self.fake(url)
        if self._index is not None:
            hit = self._index.get(key_of(url))
            if not hit:
                raise NetError(f"offline: no recorded response for {key_of(url)}")
            self._count(host)
            return hit.get("final") or url, (Path(self.replay) / hit["file"]).read_bytes()
        last = ""
        for k in range(max(1, tries)):
            self._wait(host)
            self._count(host)
            try:
                req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    final, body = r.geturl(), r.read()
                if self.record:
                    with self._lock:
                        self.put(self.record, url, body, final)
                return final, body
            except urllib.error.HTTPError as e:
                last = f"HTTP {e.code}"
                # 4xx other than "too many requests" will not change on a retry
                if e.code != 429 and 400 <= e.code < 500:
                    break
            except Exception as e:  # timeouts, resets, DNS
                last = f"{type(e).__name__}: {e}"
            if k + 1 < tries:
                self.sleep(5 + 5 * k)
        raise NetError(f"{last} for {key_of(url)}")

    def json(self, url: str, *, tries: int = 6, timeout: int = 120) -> dict:
        _, body = self.get(url, tries=tries, timeout=timeout)
        try:
            return json.loads(body.decode("utf-8", "replace"))
        except ValueError as e:
            raise NetError(f"not JSON from {key_of(url)}: {e}") from None
