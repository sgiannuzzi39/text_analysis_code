# scraper_playwright.py
"""
Playwright-based scraper that actually interacts with pages:
- opens section pages
- scrolls to load infinite content
- clicks pagination / "load more" buttons when found
- collects article URLs and visits them (rendered)
- extracts title, byline, date, body
- sanitizes bylines (removes AI phrases)
- writes article text files and appends articles_index.csv

Note: Playwright runs a real browser. Use responsibly and obey robots.txt and terms of service.
"""

import os
import re
import csv
import time
import hashlib
import logging
from urllib.parse import urljoin, urlparse
from datetime import datetime
from typing import List, Set, Dict, Optional

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout

# ---------- config ----------
OUTPUT_BASE = "/Users/sofiagiannuzzi/Desktop/text_analysis_code/output"
CSV_PATH = os.path.join(OUTPUT_BASE, "articles_index.csv")
REGULAR_DIR = os.path.join(OUTPUT_BASE, "regular_articles")

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"

SITES = [
    {
        "name": "Cape Cod Times",
        "base": "https://eu.capecodtimes.com/",
        "folder": "cape_code",
        "seeds": [
            "https://eu.capecodtimes.com/",
            "https://eu.capecodtimes.com/section/news",
            "https://eu.capecodtimes.com/section/entertainment",
            "https://eu.capecodtimes.com/section/community"
        ]
    },
    {
        "name": "Patriot Ledger",
        "base": "https://eu.patriotledger.com/",
        "folder": "patriot",
        "seeds": [
            "https://eu.patriotledger.com/",
            "https://eu.patriotledger.com/news",
        ]
    },
    {
        "name": "Metrowest Daily News",
        "base": "https://eu.metrowestdailynews.com/",
        "folder": "metrowest",
        "seeds": [
            "https://eu.metrowestdailynews.com/",
            "https://eu.metrowestdailynews.com/news",
        ]
    },
    {
        "name": "Wicked Local",
        "base": "https://eu.wickedlocal.com/",
        "folder": "wicked",
        "seeds": [
            "https://eu.wickedlocal.com/",
            "https://eu.wickedlocal.com/news",
        ]
    },
]

# Playwright timing
PAGE_LOAD_TIMEOUT = 15_000  # ms
CLICK_TIMEOUT = 8_000
SCROLL_PAUSE = 0.6  # seconds between scroll steps
SCROLL_STEPS = 30

# Rate limiting
PAGE_DELAY = 0.4  # seconds between requests

# Byline sanitization (same patterns)
AI_PATTERNS = [
    r"reporter\s+assisted\s+by\s+AI",
    r"AI-assisted\s+reporter",
    r"assisted\s+by\s+AI",
    r"AI\s+assisted",
    r"assisted\s+by\s+Artificial\s+Intelligence",
    r"with\s+the\s+assistance\s+of\s+AI",
    r"with\s+the\s+assistance\s+of\s+Artificial\s+Intelligence",
]
AI_RE = re.compile(r"(?i)(" + r"|".join(AI_PATTERNS) + r")")

# ---------- logging ----------
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("pw-scraper")

# ---------- helpers ----------
def slugify(s: str, maxlen:int=140) -> str:
    s = (s or "").strip().lower()
    s = re.sub(r"[^\w\s-]", "", s)
    s = re.sub(r"[-\s]+", "-", s)
    return s[:maxlen].strip("-_")

def safe_filename(s: str) -> str:
    return re.sub(r'[\\/:"*?<>|]+', "", s)

def now_iso_z() -> str:
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"

def normalize_url(u: str) -> str:
    p = urlparse(u)
    return p._replace(query="", fragment="").geturl()

def fingerprint(title: str, text: str, chars: int = 500) -> str:
    key = (title or "").strip()[:300] + "\n" + (text or "")[:chars]
    return hashlib.sha1(key.encode("utf-8")).hexdigest()

# CSV helpers
CSV_HEADER = ["filename","publication","url","iso_date","raw_date","byline","folder"]
def ensure_csv_header(csv_path: str):
    d = os.path.dirname(csv_path)
    if d and not os.path.exists(d):
        os.makedirs(d, exist_ok=True)
    if not os.path.exists(csv_path) or os.path.getsize(csv_path) == 0:
        with open(csv_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=CSV_HEADER)
            writer.writeheader()
            fh.flush()

def append_csv_row(csv_path: str, row: Dict):
    ensure_csv_header(csv_path)
    with open(csv_path, "a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_HEADER)
        writer.writerow(row)
        fh.flush()

def sanitize_byline(s: str) -> str:
    if not s:
        return ""
    cleaned = AI_RE.sub("", s)
    cleaned = re.sub(r"\s*[\|\-–—]+\s*", " | ", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    cleaned = cleaned.strip(" :,-|")
    if len(cleaned) < 2:
        return ""
    return cleaned

# ---------- Playwright crawling helpers ----------
def scroll_page_to_bottom(page):
    # incremental scroll to bottom to trigger lazy-load/infinite scroll
    for i in range(SCROLL_STEPS):
        page.evaluate("window.scrollBy(0, document.body.scrollHeight / %d)" % max(1, SCROLL_STEPS))
        time.sleep(SCROLL_PAUSE)

def click_until_no_more(page, selector, max_clicks=10):
    """Click a 'load more' or 'next' button repeatedly until it's gone or max_clicks reached."""
    for i in range(max_clicks):
        try:
            btn = page.query_selector(selector)
            if not btn:
                return
            btn.click(timeout=CLICK_TIMEOUT)
            time.sleep(0.8)
            scroll_page_to_bottom(page)
        except PlaywrightTimeout:
            return
        except Exception:
            return

def collect_links_from_page(page, base_domain) -> Set[str]:
    """Return set of absolute URLs found on the currently-loaded page that are same-domain."""
    anchors = page.query_selector_all("a[href]")
    urls = set()
    for a in anchors:
        try:
            href = a.get_attribute("href")
            if not href:
                continue
            absu = urljoin(page.url, href)
            if urlparse(absu).netloc == urlparse(base_domain).netloc:
                # normalize: remove fragments/queries
                urls.add(normalize_url(absu))
        except Exception:
            continue
    return urls

# ---------- Article extraction from rendered page ----------
def extract_article_from_rendered(page) -> Optional[Dict]:
    """Given a Playwright page on an article, return parsed dict or None if not found."""
    html = page.content()
    soup = None
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "lxml")
    except Exception:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")

    # title
    title = ""
    og = soup.find("meta", property="og:title")
    if og and og.get("content"):
        title = og["content"].strip()
    if not title:
        h1 = soup.find("h1")
        if h1 and h1.get_text(strip=True):
            title = h1.get_text(strip=True)
    if not title and soup.title and soup.title.string:
        title = soup.title.string.strip()

    # byline
    byline = ""
    byline_tags = soup.find_all(class_=re.compile(r"(byline|author)", re.I))
    if byline_tags:
        bt = [t.get_text(" ", strip=True) for t in byline_tags if t.get_text(strip=True)]
        if bt:
            byline = sorted(bt, key=len, reverse=True)[0]
    else:
        # try first paragraphs for "By Name"
        for p in soup.find_all(["p", "div"], limit=12):
            m = re.match(r"^\s*(By|BY)\s+(.{2,120})", p.get_text().strip())
            if m:
                byline = p.get_text(" ", strip=True)
                break
    byline = sanitize_byline(byline)

    # date
    raw_date = ""
    iso_date = ""
    meta_date = soup.find("meta", property="article:published_time")
    if not meta_date:
        meta_date = soup.find("meta", attrs={"name":"ptime"}) or soup.find("meta", attrs={"itemprop":"datePublished"})
    if meta_date and meta_date.get("content"):
        raw_date = meta_date["content"].strip()
    else:
        tt = soup.find("time")
        if tt:
            raw_date = tt.get("datetime") or tt.get_text(strip=True)
    if raw_date:
        try:
            from dateutil import parser as date_parser
            dt = date_parser.parse(raw_date)
            iso_date = dt.isoformat() if dt.tzinfo else dt.replace(microsecond=0).isoformat() + "Z"
        except Exception:
            iso_date = ""

    # body
    article_text = ""
    art = soup.find("article")
    if art:
        ps = art.find_all("p")
        article_text = "\n\n".join([p.get_text(" ", strip=True) for p in ps if p.get_text(strip=True)])
    if not article_text:
        # search for likely containers
        candidates = soup.find_all(class_=re.compile(r"(article|story|entry).*body|content|article-body|story-body|entry-content", re.I))
        longest = ""
        for c in candidates:
            ps = c.find_all("p")
            t = "\n\n".join([p.get_text(" ", strip=True) for p in ps if p.get_text(strip=True)])
            if len(t) > len(longest):
                longest = t
        if longest:
            article_text = longest
    if not article_text:
        main = soup.find("main") or soup.find("div", id=re.compile(r"(main|content|primary)", re.I)) or soup.body
        if main:
            ps = main.find_all("p")
            article_text = "\n\n".join([p.get_text(" ", strip=True) for p in ps if p.get_text(strip=True)])

    if not article_text or len(article_text) < 200:
        return None

    return {"title": title, "byline": byline, "iso_date": iso_date, "raw_date": raw_date, "text": article_text}

# ---------- Main Playwright scraping flow ----------
def run_playwright_scrape(target_each=50):
    ensure_csv_header(CSV_PATH)
    os.makedirs(REGULAR_DIR, exist_ok=True)

    # build fingerprint set from existing files
    existing_fps = set()
    for root, dirs, files in os.walk(REGULAR_DIR):
        for fn in files:
            if not fn.lower().endswith(".txt"):
                continue
            path = os.path.join(root, fn)
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    c = fh.read()
                m = re.search(r"^Title:\s*'(?P<title>.*?)'\s*$", c, flags=re.MULTILINE)
                body = c.split("\n\n",1)[1] if "\n\n" in c else c
                existing_fps.add(fingerprint(m.group("title") if m else "", body))
            except Exception:
                pass
    logger.info("Loaded %d existing fingerprints", len(existing_fps))

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)  # set headless=False for debugging
        context = browser.new_context(user_agent=USER_AGENT, viewport={"width":1280,"height":800})
        page = context.new_page()

        for site in SITES:
            site_folder = os.path.join(REGULAR_DIR, site["folder"])
            os.makedirs(site_folder, exist_ok=True)
            collected = 0
            seen_urls = set()  # per-site seen
            candidate_urls = set()

            logger.info("Starting site: %s", site["name"])

            # 1) visit seeds, scroll, try to click "load more" if present, collect links
            for seed in site["seeds"]:
                try:
                    page.goto(seed, timeout=PAGE_LOAD_TIMEOUT)
                except Exception as e:
                    logger.warning("seed load failed %s : %s", seed, e)
                    continue
                # attempt incremental scroll
                try:
                    scroll_page_to_bottom(page)
                except Exception:
                    pass
                # try clicking "load more" commonly used selectors
                for selector in ["button.load-more", "button.btn-load-more", "a.load-more", "button[data-action='load-more']", "a[rel='next']", "a.next, a.pagination__next"]:
                    try:
                        click_until_no_more(page, selector, max_clicks=10)
                    except Exception:
                        pass
                # collect links
                found = collect_links_from_page(page, site["base"])
                logger.info("seed %s found %d links", seed, len(found))
                candidate_urls.update(found)
                time.sleep(PAGE_DELAY)

            # 2) If not enough, try sitemap quick fetch via requests (non-JS), helpful if available
            try:
                import requests
                parsed = urlparse(site["base"])
                domain_root = f"{parsed.scheme}://{parsed.netloc}"
                try_urls = [domain_root + "/sitemap.xml", domain_root + "/sitemap_index.xml"]
                for u in try_urls:
                    try:
                        r = requests.get(u, timeout=10, headers={"User-Agent": USER_AGENT})
                        if r.status_code == 200 and "<urlset" in r.text:
                            # very simple rough extract of <loc>
                            locs = re.findall(r"<loc>(.*?)</loc>", r.text)
                            for l in locs:
                                if urlparse(l).netloc == urlparse(domain_root).netloc:
                                    candidate_urls.add(normalize_url(l))
                    except Exception:
                        pass
            except Exception:
                pass

            # apply heuristics ordering: prefer URLs that look like article pages
            def is_article_like(u):
                return bool(re.search(r"/\d{4}/\d{2}/\d{2}/", u) or "/story/" in u or "/news/" in u or re.search(r"/\d{4}/", u))
            article_candidates = [u for u in candidate_urls if is_article_like(u)]
            # if few article-like, include others
            if len(article_candidates) < target_each:
                article_candidates = list(candidate_urls)

            logger.info("Site %s: %d candidate article-like URLs collected", site["name"], len(article_candidates))

            # 3) visit article candidates (rendered) and extract
            for url in article_candidates:
                if collected >= target_each:
                    break
                if normalize_url(url) in seen_urls:
                    continue
                seen_urls.add(normalize_url(url))
                if not allowed_to_scrape(url):
                    logger.info("Robots disallow %s - skipping", url)
                    continue
                try:
                    page.goto(url, timeout=PAGE_LOAD_TIMEOUT)
                except Exception as e:
                    logger.debug("Failed to load %s : %s", url, e)
                    continue
                # small wait for JS rendering
                time.sleep(0.6)
                parsed = extract_article_from_rendered(page)
                if not parsed:
                    # save debug HTML for inspection
                    debug_dir = os.path.join(OUTPUT_BASE, "debug_html", site["folder"])
                    os.makedirs(debug_dir, exist_ok=True)
                    fn = hashlib.sha1(url.encode("utf-8")).hexdigest()[:12] + ".html"
                    with open(os.path.join(debug_dir, fn), "w", encoding="utf-8") as fh:
                        fh.write("<!-- " + url + " -->\n")
                        fh.write(page.content())
                    logger.info("No article body found, saved debug HTML for %s", url)
                    continue

                # dedupe by fingerprint
                fp = fingerprint(parsed["title"], parsed["text"])
                if fp in existing_fps:
                    logger.info("Duplicate fingerprint for %s - skipping", url)
                    continue

                # build filename and write text file
                iso_date = parsed.get("iso_date") or now_iso_z()
                datepart = iso_date.split("T")[0]
                slug = slugify(parsed.get("title","")) or "article"
                urlhash = hashlib.sha1(normalize_url(url).encode("utf-8")).hexdigest()[:8]
                filename = safe_filename(f"{datepart}_{slug[:80]}_{urlhash}.txt")
                filepath = os.path.join(site_folder, filename)
                byline_line = f"visible_class:byline:{parsed.get('byline','')}" if parsed.get("byline") else "visible_class:byline:"
                text_out = (
                    f"Title: '{parsed.get('title','')}'\n"
                    f"BylineMatch: {byline_line}\n"
                    f"Date (ISO): {parsed.get('iso_date','')}\n"
                    f"Date (raw): {parsed.get('raw_date','')}\n"
                    f"Source URL: {url}\n\n"
                    f"{parsed.get('text','')}\n"
                )
                try:
                    with open(filepath, "w", encoding="utf-8") as fh:
                        fh.write(text_out)
                        fh.flush()
                    logger.info("WROTE: %s", filepath)
                except Exception as e:
                    logger.exception("Failed write %s : %s", filepath, e)
                    continue

                # append CSV row
                row = {
                    "filename": filename,
                    "publication": site["name"],
                    "url": url,
                    "iso_date": parsed.get("iso_date",""),
                    "raw_date": parsed.get("raw_date",""),
                    "byline": parsed.get("byline",""),
                    "folder": site["folder"],
                }
                append_csv_row(CSV_PATH, row)
                existing_fps.add(fp)
                collected += 1
                time.sleep(PAGE_DELAY)

        browser.close()

# tiny robots check helper (uses /robots.txt to check if crawling allowed for path)
def allowed_to_scrape(u: str) -> bool:
    try:
        parsed = urlparse(u)
        base = f"{parsed.scheme}://{parsed.netloc}"
        robots = base + "/robots.txt"
        import requests
        r = requests.get(robots, timeout=6, headers={"User-Agent": USER_AGENT})
        if r.status_code != 200:
            return True
        # naive check: if Disallow: / is present, skip; otherwise allow.
        # This is a simple heuristic — for full support use urllib.robotparser.
        text = r.text.lower()
        # basic check for disallowing all
        if "disallow: /" in text:
            # attempt to be smarter: check specific path
            parts = text.splitlines()
            rp = None
            try:
                import urllib.robotparser
                rp = urllib.robotparser.RobotFileParser()
                rp.set_url(robots)
                rp.read()
                return rp.can_fetch(USER_AGENT, u)
            except Exception:
                return False
        return True
    except Exception:
        return True

if __name__ == "__main__":
    # default small run
    run_playwright_scrape(target_each=10)
