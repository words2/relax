#!/usr/bin/env python3
import json, re, hashlib, html
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse
import requests
import feedparser
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
CFG = json.loads((ROOT / "sources.json").read_text(encoding="utf-8"))
S = CFG["settings"]
POSTS_FILE = ROOT / "posts.json"
posts = json.loads(POSTS_FILE.read_text(encoding="utf-8")) if POSTS_FILE.exists() else []
known = {p.get("id") for p in posts}
first_run = not posts
NOW = datetime.now(timezone.utc).isoformat(timespec="seconds")

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

NAMES = {
    "bbc.com": "BBC", "bbc.co.uk": "BBC", "sme.sk": "SME", "blog.sme.sk": "SME Blog",
    "hry.sme.sk": "SME Hry", "dennikn.sk": "Denník N", "taz.de": "taz",
    "ta3.com": "TA3", "aktuality.sk": "Aktuality", "doma.aktuality.sk": "Aktuality Doma",
    "tagesschau.de": "tagesschau", "koeln.de": "koeln.de", "radioeins.de": "radioeins",
}

def clean_text(s):
    s = BeautifulSoup(html.unescape(s or ""), "html.parser").get_text(" ", strip=True)
    return re.sub(r"\s+", " ", s).strip()

def norm_url(u):
    u = u.strip().split("#")[0]
    return u.rstrip("/")

def make_id(url):
    return hashlib.sha256(norm_url(url).encode()).hexdigest()[:20]

def host(url):
    return urlparse(url).netloc.lower().removeprefix("www.")

def source_name(url):
    h = host(url)
    return NAMES.get(h) or NAMES.get(".".join(h.split(".")[-2:])) or h

def parse_dt(s):
    if not s:
        return ""
    try:
        d = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.astimezone(timezone.utc).isoformat(timespec="seconds")
    except Exception:
        return ""

def extract_entry_image(e):
    for key in ("media_content", "media_thumbnail"):
        items = e.get(key) or []
        if isinstance(items, dict):
            items = [items]
        for item in items:
            if isinstance(item, dict) and item.get("url"):
                return item["url"]
    for key in ("enclosures", "links"):
        for item in e.get(key) or []:
            if not isinstance(item, dict):
                continue
            typ = (item.get("type") or "").lower()
            href = item.get("href") or item.get("url")
            if href and (typ.startswith("image/") or "image" in (item.get("rel") or "").lower()):
                return href
    # first <img> in the description/content
    raw = e.get("summary", "") or ""
    for c in e.get("content") or []:
        raw += c.get("value", "")
    m = re.search(r'<img[^>]+src=["\']([^"\']+)', raw)
    return m.group(1) if m else ""

def parse_feed(content, source_url):
    d = feedparser.parse(content)
    out = []
    for e in d.entries:
        url, title = e.get("link"), clean_text(e.get("title", ""))
        if not url or not title:
            continue
        dt = ""
        for key in ("published_parsed", "updated_parsed", "created_parsed"):
            if e.get(key):
                try:
                    dt = datetime(*e[key][:6], tzinfo=timezone.utc).isoformat(timespec="seconds")
                    break
                except Exception:
                    pass
        out.append({
            "id": make_id(url), "title": title, "url": url,
            "source": source_name(source_url), "date": dt,
            "summary": clean_text(e.get("summary", "") or e.get("description", ""))[:500],
            "image": extract_entry_image(e),
        })
    return out

def discover_feed_urls(page_url, content):
    # Only feeds declared by the page itself (section-specific), no site-wide guesses,
    # so a "travel" source doesn't pull in the whole site.
    soup = BeautifulSoup(content, "html.parser")
    urls = []
    for link in soup.find_all("link", href=True):
        typ = (link.get("type") or "").lower()
        rel = " ".join(link.get("rel") or []).lower()
        if "alternate" in rel and ("rss" in typ or "atom" in typ):
            urls.append(urljoin(page_url, link["href"]))
    return list(dict.fromkeys(urls))

def reg_domain(url):
    return ".".join(host(url).split(".")[-2:])

def html_fallback(page_url, content, limit=8):
    soup = BeautifulSoup(content, "html.parser")
    out, seen = [], set()
    for a in soup.find_all("a", href=True):
        title = clean_text(a.get_text(" ", strip=True))
        href = urljoin(page_url, a["href"])
        if not (20 <= len(title) <= 220) or not href.startswith(("http://", "https://")):
            continue
        if reg_domain(href) != reg_domain(page_url) or norm_url(href) == norm_url(page_url):
            continue
        if any(x in href.lower() for x in ("/login", "/search", "/tag/", "/category/", "/tema/")):
            continue
        if len([s for s in urlparse(href).path.split("/") if s]) < 2:
            continue
        key = make_id(href)
        if key in seen:
            continue
        seen.add(key)
        out.append({"id": key, "title": title, "url": href, "source": source_name(page_url),
                    "date": "", "summary": "", "image": ""})
        if len(out) >= limit:
            break
    return out
def find_date(soup):
    for tag in soup.find_all("script", type="application/ld+json"):
        m = re.search(r'"datePublished"\s*:\s*"([^"]+)"', tag.get_text() or "")
        if m and parse_dt(m.group(1)):
            return parse_dt(m.group(1))
    t = soup.find("time", attrs={"datetime": True})
    return parse_dt(t["datetime"]) if t else ""
def enrich_article(session, post):
    try:
        r = session.get(post["url"], timeout=8)
        if not r.ok:
            return post
        soup = BeautifulSoup(r.content, "html.parser")

        def meta(*names):
            for n in names:
                tag = (soup.find("meta", attrs={"property": n}) or soup.find("meta", attrs={"name": n})
                       or soup.find("meta", attrs={"itemprop": n}))
                if tag and tag.get("content"):
                    return clean_text(tag["content"])
            return ""

        image = meta("og:image", "twitter:image", "twitter:image:src")
        desc = meta("og:description", "description", "twitter:description")
        title = meta("og:title", "twitter:title")
        date = parse_dt(meta("article:published_time", "og:article:published_time", "datePublished", "date")) or find_date(soup)
        if image and not post.get("image"):
            post["image"] = urljoin(post["url"], image)
        elif image:
            post["image"] = urljoin(post["url"], post["image"])
        if desc and not post.get("summary"):
            post["summary"] = desc[:500]
        if title and not post.get("from_feed_title"):
            post["title"] = title
        if date and not post.get("date"):
            post["date"] = date
    except Exception:
        pass
    return post
    
import time
from concurrent.futures import ThreadPoolExecutor

session = requests.Session()
session.headers.update({"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8", "Accept-Language": "sk,en;q=0.8,de;q=0.6"})

START = time.time()
BUDGET = 200  # sekundy; potom sa už stránky článkov neotvárajú
TIMEOUT = min(S.get("request_timeout_seconds", 10), 10)
limit = S.get("initial_posts_per_source", 3) if first_run else S.get("posts_per_source", 30)

def fetch_source(item):
    page_url = item["url"]
    try:
        r = session.get(page_url, timeout=TIMEOUT)
        r.raise_for_status()
        found, from_feed = [], False
        if "xml" in (r.headers.get("content-type") or "").lower() or r.text.lstrip().startswith(("<?xml", "<rss", "<feed")):
            found, from_feed = parse_feed(r.content, page_url), True
        else:
            for feed_url in discover_feed_urls(page_url, r.content):
                try:
                    fr = session.get(feed_url, timeout=TIMEOUT)
                    if fr.ok:
                        cand = parse_feed(fr.content, page_url)
                        if cand:
                            found, from_feed = cand, True
                            break
                except Exception:
                    pass
        if not found:
            found = html_fallback(page_url, r.content, limit=limit)
        print(f"{page_url}: {len(found)} found, rss={from_feed}")
        for p in found:
            p["from"] = page_url
            p["from_feed_title"] = from_feed
        return found[:limit]
    except Exception as e:
        print("SOURCE ERROR:", page_url, repr(e))
        return []

with ThreadPoolExecutor(max_workers=8) as ex:
    results = list(ex.map(fetch_source, CFG["sources"]))

added = []
for found in results:
    for p in found:
        if p["id"] in known:
            continue
        known.add(p["id"])
        added.append(p)

def finish(p):
    # stránku článku otvárame len keď feed nedal všetko a nevyčerpal sa časový limit
    complete = p.get("from_feed_title") and p.get("image") and p.get("summary") and p.get("date")
    if not complete and time.time() - START < BUDGET:
        enrich_article(session, p)
    p.pop("from_feed_title", None)
    if not p.get("date"):
        p["date"] = NOW
    return p

with ThreadPoolExecutor(max_workers=12) as ex:
    added = list(ex.map(finish, added))

posts = added + posts
posts.sort(key=lambda p: p.get("date") or "", reverse=True)
posts = posts[:S["max_posts"]]
POSTS_FILE.write_text(
    "[\n" + ",\n".join(json.dumps(p, ensure_ascii=False, separators=(",", ":")) for p in posts) + "\n]\n",
    encoding="utf-8")
print("Added:", len(added), "Total:", len(posts), "Seconds:", int(time.time() - START))
