"""M1 news scraper: public RSS/Atom only (stdlib parser, no feedparser needed).

Rules: robots.txt respected, <=1 req/s per host, 10 s timeout, disk cache, dedupe by
sha1(url)[:16], KAS-relevance tagging. Offline in mock mode (KASPA_MODE=mock) via
tests/fixtures/news_<feed>.xml. Paper trading / TN10 only; no personal data, no login walls.
"""
from __future__ import annotations

import hashlib
import html
import re
import threading
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from urllib import robotparser
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from . import netutil
from .contracts import NewsItem

ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_CACHE = ROOT / "data" / "cache" / "news"
FIXTURES = ROOT / "tests" / "fixtures"

# Verified live 2026-11-28 (HTTP 200, valid RSS/Atom, allowed by robots.txt).
FEEDS: dict[str, str] = {
    "coindesk": "https://www.coindesk.com/arc/outboundfeeds/rss",
    "cointelegraph": "https://cointelegraph.com/rss",
    "decrypt": "https://decrypt.co/feed",
    "kaspa_medium": "https://medium.com/feed/kaspa-currency",
    "rusty_kaspa_releases": "https://github.com/kaspanet/rusty-kaspa/releases.atom",
}
# Feeds that are about Kaspa by construction (always relevant).
KAS_NATIVE = {"kaspa_medium", "rusty_kaspa_releases"}

USER_AGENT = "sesamek-news/0.1 (paper-trading research; public RSS only)"
TIMEOUT = 10.0
MIN_INTERVAL = 1.0          # seconds between requests to one host
CACHE_TTL = 300             # feed cache seconds
ROBOTS_TTL = 86400
MAX_BYTES = 3_000_000
SUMMARY_MAX = 500

_KAS_STRONG = re.compile(r"\b(kaspa|kas|ghostdag|rusty[- ]kaspa|kaspad|kaspanet|krc-?20|kasplex|kaspian)\b", re.I)
_KAS_WEAK = re.compile(r"\b(blockdag|proof[- ]of[- ]work|pow|asic|kheavyhash|miner|mining)\b", re.I)

_last_hit: dict[str, float] = {}


_is_mock = netutil.is_mock
_throttle_lock = threading.Lock()


def item_id(url: str) -> str:
    return hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]


def normalize_url(url: str) -> str:
    """Strip fragment and tracking params so the same article dedupes."""
    p = urlsplit(url.strip())
    q = [(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith(("utm_", "fbclid", "gclid", "source"))]
    return urlunsplit((p.scheme, p.netloc, p.path, urlencode(q), ""))


def _plain(text: str, limit: int = SUMMARY_MAX) -> str:
    t = re.sub(r"(?is)<(script|style).*?</\1>", " ", text or "")
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:limit]


def _ts(text: Optional[str], default: int) -> int:
    if not text:
        return default
    text = text.strip()
    try:
        return int(parsedate_to_datetime(text).timestamp())
    except Exception:
        pass
    try:
        d = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return int(d.timestamp())
    except Exception:
        return default


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _child_text(el: ET.Element, *names: str) -> str:
    for c in el:
        if _local(c.tag) in names and (c.text or "").strip():
            return c.text.strip()
    return ""


def parse_feed(xml_bytes: bytes | str, source: str, now: Optional[int] = None) -> list[NewsItem]:
    """Parse RSS 2.0 or Atom into NewsItems. Returns [] on malformed/hostile XML."""
    now = int(now if now is not None else time.time())
    raw = xml_bytes.encode("utf-8") if isinstance(xml_bytes, str) else xml_bytes
    if len(raw) > MAX_BYTES or re.search(rb"<!(DOCTYPE|ENTITY)", raw[:4096] + raw, re.I):
        return []  # refuse entity-expansion tricks / oversized bodies
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return []
    out: list[NewsItem] = []
    for el in root.iter():
        kind = _local(el.tag)
        if kind not in ("item", "entry"):
            continue
        title = _plain(_child_text(el, "title"), 300)
        url = ""
        if kind == "item":
            url = _child_text(el, "link") or _child_text(el, "guid")
        else:
            for c in el:
                if _local(c.tag) == "link" and c.get("href") and c.get("rel", "alternate") == "alternate":
                    url = c.get("href", "")
                    break
        if not (title and url.startswith(("http://", "https://"))):
            continue
        url = normalize_url(url)
        body = _child_text(el, "description", "summary") or _child_text(el, "encoded", "content")
        pub = _child_text(el, "pubDate", "published", "date", "updated")
        out.append({
            "id": item_id(url), "source": source, "title": title, "url": url,
            "published_ts": _ts(pub, now), "summary": _plain(body), "fetched_ts": now,
        })
    return out


def kas_relevance(item: NewsItem) -> float:
    """0..1 heuristic: strong Kaspa terms in title weigh most; PoW terms are weak hints."""
    title, summ = item["title"], item["summary"]
    s = 0.0
    if _KAS_STRONG.search(title):
        s += 0.7
    if _KAS_STRONG.search(summ):
        s += 0.3
    if _KAS_WEAK.search(title + " " + summ):
        s += 0.15
    if item["source"] in KAS_NATIVE:
        s = max(s, 0.6)
    return round(min(s, 1.0), 2)


def is_kas_relevant(item: NewsItem, threshold: float = 0.5) -> bool:
    return kas_relevance(item) >= threshold


def tag_items(items: list[NewsItem]) -> dict[str, dict[str, Any]]:
    """Side table (contract shape stays frozen): id -> {"kas_relevance", "kas"}."""
    return {i["id"]: {"kas_relevance": (r := kas_relevance(i)), "kas": r >= 0.5} for i in items}


# ---------------------------------------------------------------- network ---
def _throttle(host: str) -> None:
    with _throttle_lock:                      # held across the wait: concurrent threads queue per process
        wait = MIN_INTERVAL - (time.monotonic() - _last_hit.get(host, 0.0))
        if wait > 0:
            time.sleep(wait)
        _last_hit[host] = time.monotonic()


def _fresh(path: Path, ttl: int) -> bool:
    try:
        return time.time() - path.stat().st_mtime < ttl
    except OSError:
        return False


class _Resp:
    """Minimal buffered response (body capped at MAX_BYTES+1 so callers can detect oversize)."""
    def __init__(self, status_code: int, content: bytes, encoding: str = "utf-8"):
        self.status_code, self.content, self._enc = status_code, content, encoding

    @property
    def text(self) -> str:
        return self.content.decode(self._enc or "utf-8", "replace")


MAX_REDIRECTS = 2


def _get(http, url: str, cache: Optional[Path] = None):
    """GET with manual redirects (max 2): every hop is throttled per host, https only, and a hop to a new host
    re-checks that host's robots.txt (when `cache` is given). The body is streamed and cut at MAX_BYTES+1."""
    start_host = urlsplit(url).netloc
    for hop in range(MAX_REDIRECTS + 1):
        _throttle(urlsplit(url).netloc)
        with http.stream("GET", url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT,
                         follow_redirects=False) as r:
            loc = r.headers.get("location")
            if 300 <= r.status_code < 400 and loc:
                if hop == MAX_REDIRECTS:
                    raise RuntimeError("too many redirects")
                nxt = urljoin(url, loc)
                if urlsplit(nxt).scheme != "https":
                    raise RuntimeError("redirect to non-https refused")
                if cache is not None and urlsplit(nxt).netloc != start_host and not robots_allows(nxt, http, cache):
                    raise RuntimeError("redirect target disallowed by robots.txt")
                url = nxt
                continue
            buf = bytearray()
            for chunk in r.iter_bytes():
                buf.extend(chunk)
                if len(buf) > MAX_BYTES:
                    break
            return _Resp(r.status_code, bytes(buf), r.encoding or "utf-8")
    raise RuntimeError("unreachable")


def robots_allows(url: str, http, cache: Path) -> bool:
    p = urlsplit(url)
    rp_file = cache / f"robots_{re.sub(r'[^a-z0-9]', '_', p.netloc)}.txt"
    text: Optional[str] = None
    if _fresh(rp_file, ROBOTS_TTL):
        text = rp_file.read_text("utf-8", "replace")
    else:
        try:
            r = _get(http, f"{p.scheme}://{p.netloc}/robots.txt")
            if r.status_code == 200:
                text = r.text
            elif 400 <= r.status_code < 500:
                text = ""  # no robots.txt = allowed
            if text is not None:
                rp_file.write_text(text, "utf-8")
        except Exception:
            text = rp_file.read_text("utf-8", "replace") if rp_file.exists() else None
    if text is None:
        return False  # cannot verify -> do not scrape
    rp = robotparser.RobotFileParser()
    rp.parse(text.splitlines())
    return rp.can_fetch(USER_AGENT, url) and rp.can_fetch("*", url)


def _resolve(feeds: Optional[list[str]]) -> list[tuple[str, str]]:
    if not feeds:
        return list(FEEDS.items())
    out = []
    for f in feeds:
        if f in FEEDS:
            out.append((f, FEEDS[f]))
        elif f.startswith("https://"):
            out.append((urlsplit(f).netloc.replace("www.", "").split(".")[0], f))
    return out


def _load_feed(name: str, url: str, mock: bool, http, cache: Path) -> Optional[bytes]:
    if mock:
        fx = FIXTURES / f"news_{name}.xml"
        return fx.read_bytes() if fx.exists() else None
    cf = cache / f"{name}.xml"
    if _fresh(cf, CACHE_TTL):
        return cf.read_bytes()
    own = http is None
    if own:
        import httpx
        http = httpx.Client()
    try:
        if not robots_allows(url, http, cache):
            return cf.read_bytes() if cf.exists() else None
        r = _get(http, url, cache)
        if r.status_code == 200 and len(r.content) <= MAX_BYTES:
            cf.write_bytes(r.content)
            return r.content
    except Exception:
        pass
    finally:
        if own:
            http.close()
    return cf.read_bytes() if cf.exists() else None  # stale cache beats nothing


def fetch_news(feeds: list[str] | None = None, limit: int = 30, mock: bool | None = None,
               http=None, cache_dir: str | None = None) -> list[NewsItem]:
    """Deduped items, KAS-relevant first then newest. Never raises on network trouble."""
    mock = _is_mock(mock)
    cache = Path(cache_dir) if cache_dir else DEFAULT_CACHE
    if not mock:
        cache.mkdir(parents=True, exist_ok=True)
    now = int(time.time())
    seen: dict[str, NewsItem] = {}
    for name, url in _resolve(feeds):
        body = _load_feed(name, url, mock, http, cache)
        if not body:
            continue
        for it in parse_feed(body, name, now):
            seen.setdefault(it["id"], it)
    items = sorted(seen.values(), key=lambda i: (kas_relevance(i) >= 0.5, i["published_ts"]), reverse=True)
    return items[:max(0, limit)]
