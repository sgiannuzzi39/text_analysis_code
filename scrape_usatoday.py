#!/usr/bin/env python3
"""
scrape_usatoday.py

Scrapes https://eu.usatoday.com/ (USA Today EU edition) and writes article text files and
a CSV index at ~/Desktop/text_analysis_code/output/articles_index.csv.

Usage:
    python scrape_usatoday.py --target 1000
    python scrape_usatoday.py --target 50 --debug
    python scrape_usatoday.py --target 200 --playwright

Notes:
 - Be respectful of site terms and robots.txt.
 - For best yield on JS-driven pages, use --playwright (requires Playwright installed).
"""

import os
import re
import csv
import time
import json
import hashlib
import logging
import argparse
from typing import Optional, Dict, List, Set, Tuple
from datetime import datetime
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from dateutil import parser as date_parser
from tqdm import tqdm
import urllib.robotparser
import xml.etree.ElementTree as ET

# Optional import for Playwright mode (import at runtime if requested)
PLAYWRIGHT_AVAILABLE = False
try:
    from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout
    PLAYWRIGHT_AVAILABLE = True
except Exception:
    PLAYWRIGHT_AVAILABLE = False

# ----- Config -----
OUTPUT_BASE = os.path.join(os.path.expanduser("~"), "Desktop", "text_analysis_code", "output")
SITE_FOLDER_NAME = "usatoday"
SITE_OUTPUT_DIR = os.path.join(OUTPUT_BASE, "regular_articles", SITE_FOLDER_NAME)
CSV_PATH = os.path.join(OUTPUT_BASE, "articles_index.csv")
PUBLICATION = "USA Today (EU)"
BASE_URL = "https://eu.usatoday.com/"

USER_AGENT = "Mozilla/5.0 (compatible; NewsScraper/1.0; +https://example.com/bot)"
HEADERS = {"User-Agent": USER_AGENT}
REQUEST_TIMEOUT = 15
DELAY_BETWEEN_REQUESTS = 0.8

CSV_HEADER = ["filename", "publication", "url", "iso_date", "raw_date", "byline", "folder"]

# Crawl tuning
MAX_CRAWL_PAGES = 20000
BFS_MAX_DEPTH = 6
MAX_CANDIDATE_MULTIPLIER = 8

# Byline sanitization patterns to remove AI phrases
AI_BYLINE_PATTERNS = [
    r"reporter\s+assisted\s+by\s+AI",
    r"AI-assisted\s+reporter",
    r"assisted\s+by\s+AI",
    r"\bAI\b",
    r"Artificial\s+Intelligence",
    r"AI\s+assisted",
    r"with\s+the\s+assistance\s+of\s+AI",
]
AI_BYLINE_RE = re.compile(r"(?i)(" + r"|".join(AI_BYLINE_PATTERNS) + r")")

# Logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("scrape_usatoday")

# ----- Helpers -----
def slugify(s: str, maxlen: int = 140) -> str:
    s = (s or "").strip().lower()
    s = re.sub(r"[^\w\s-]", "", s)
    s = re.sub(r"[-\s]+", "-", s)
    return s[:maxlen].strip("-_")

def safe_filename(s: str) -> str:
    return re.sub(r'[\\/:"*?<>|]+', "", s)

def now_iso_z() -> str:
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"

def fetch(url: str, session: Optional[requests.Session] = None) -> Optional[requests.Response]:
    s = session or requests
    try:
        r = s.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        r.raise_for_status()
        time.sleep(DELAY_BETWEEN_REQUESTS)
        return r
    except Exception as e:
        logger.debug("Fetch failed %s -> %s", url, e)
        return None

def normalize_url(u: str) -> str:
    p = urlparse(u)
    return p._replace(query="", fragment="").geturl()

def allowed_by_robots(url: str) -> bool:
    parsed = urlparse(url)
    root = f"{parsed.scheme}://{parsed.netloc}"
    robots_url = urljoin(root, "/robots.txt")
    rp = urllib.robotparser.RobotFileParser()
    try:
        rp.set_url(robots_url)
        rp.read()
        return rp.can_fetch(USER_AGENT, url)
    except Exception:
        # If robots can't be read, default to allow (change to False to be stricter)
        return True

def parse_sitemap_for_urls(base_url: str, max_urls: int = 2000) -> List[str]:
    parsed = urlparse(base_url)
    root = f"{parsed.scheme}://{parsed.netloc}"
    candidates = ["/sitemap.xml", "/sitemap_index.xml", "/robots.txt"]
    urls = []
    for c in candidates:
        candidate = urljoin(root, c)
        r = fetch(candidate)
        if not r:
            continue
        text = r.text
        if c.endswith("robots.txt"):
            for line in text.splitlines():
                if line.lower().startswith("sitemap:"):
                    sm = line.split(":",1)[1].strip()
                    sr = fetch(sm)
                    if not sr:
                        continue
                    try:
                        root_el = ET.fromstring(sr.content)
                    except Exception:
                        continue
                    for url_el in root_el.findall(".//{http://www.sitemaps.org/schemas/sitemap/0.9}url"):
                        loc = url_el.find("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")
                        if loc is not None and root in loc.text:
                            urls.append(loc.text)
        else:
            try:
                root_el = ET.fromstring(r.content)
            except Exception:
                continue
            for url_el in root_el.findall(".//{http://www.sitemaps.org/schemas/sitemap/0.9}url"):
                loc = url_el.find("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")
                if loc is not None and root in loc.text:
                    urls.append(loc.text)
    seen = set()
    out = []
    for u in urls:
        if u not in seen:
            seen.add(u)
            out.append(u)
        if len(out) >= max_urls:
            break
    return out

def fingerprint_from_title_and_text(title: str, text: str, chars: int = 500) -> str:
    key = (title or "").strip()[:300] + "\n" + (text or "")[:chars]
    return hashlib.sha1(key.encode("utf-8")).hexdigest()

def fingerprint_from_file(path: str) -> Optional[str]:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            content = fh.read()
        m = re.search(r"^Title:\s*'(?P<title>.*?)'\s*$", content, flags=re.MULTILINE)
        body = content.split("\n\n",1)[1] if "\n\n" in content else content
        title = m.group("title") if m else ""
        return fingerprint_from_title_and_text(title, body)
    except Exception:
        return None

def sanitize_byline(byline: str) -> str:
    if not byline:
        return ""
    cleaned = AI_BYLINE_RE.sub("", byline)
    cleaned = re.sub(r"\s*[\|\-–—]+\s*", " | ", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    cleaned = cleaned.strip(" :,-|")
    if len(cleaned) < 2 or re.fullmatch(r"(?i)(reporter|staff|by)", cleaned):
        return ""
    return cleaned

# ----- Robust date extraction -----
def _try_parse_date_string(s: str) -> str:
    if not s or not s.strip():
        return ""
    s = s.strip()
    try:
        dt = date_parser.parse(s, fuzzy=True)
        if dt.tzinfo:
            return dt.isoformat()
        else:
            return dt.replace(microsecond=0).isoformat() + "Z"
    except Exception:
        return ""

def extract_dates_from_soup(soup: BeautifulSoup, html: Optional[str] = None) -> Tuple[str, str]:
    """
    Return (iso_date, raw_date) found in the page via:
    - JSON-LD (datePublished/dateCreated/dateModified)
    - meta tags (article:published_time, pubdate, itemprop=datePublished, etc.)
    - <time> tags
    - visible text heuristics (Published/Updated labels)
    - raw HTML ISO-like regex fallback
    """
    raw_candidate = None

    # 1) JSON-LD
    try:
        for el in soup.find_all("script", type=lambda t: t and "ld+json" in t.lower()):
            text = el.string or el.get_text()
            if not text:
                continue
            try:
                data = json.loads(text)
            except Exception:
                # sometimes multiple JSON objects in same tag; try to fix common issues
                try:
                    data = json.loads("[" + text.replace("}\n{", "},{") + "]")
                except Exception:
                    continue
            items = data if isinstance(data, list) else [data]
            for item in items:
                if not isinstance(item, dict):
                    continue
                for key in ("datePublished", "dateCreated", "dateModified", "uploadDate", "datePosted"):
                    if key in item and item[key]:
                        raw_candidate = str(item[key])
                        iso = _try_parse_date_string(raw_candidate)
                        if iso:
                            return iso, raw_candidate
    except Exception:
        pass

    # 2) meta tags
    metas = [
        ("property", "article:published_time"),
        ("name", "pubdate"),
        ("name", "publish-date"),
        ("name", "publish_date"),
        ("name", "date"),
        ("itemprop", "datePublished"),
        ("name", "ptime"),
        ("name", "DC.date.issued"),
        ("name", "sailthru.date"),
        ("name", "originalPublicationDate"),
        ("property", "og:updated_time"),
        ("property", "og:published_time"),
    ]
    try:
        for attr, val in metas:
            el = soup.find("meta", attrs={attr: val})
            if el and el.get("content"):
                raw_candidate = el.get("content").strip()
                iso = _try_parse_date_string(raw_candidate)
                if iso:
                    return iso, raw_candidate
    except Exception:
        pass

    # 3) any meta with iso-ish content
    try:
        for el in soup.find_all("meta"):
            c = el.get("content") or ""
            if c and re.search(r"\d{4}-\d{2}-\d{2}", c):
                raw_candidate = c.strip()
                iso = _try_parse_date_string(raw_candidate)
                if iso:
                    return iso, raw_candidate
    except Exception:
        pass

    # 4) time elements
    try:
        for t in soup.find_all("time"):
            dt = t.get("datetime") or t.get("data-datetime") or t.get("aria-label") or t.get_text(" ", strip=True)
            if dt and re.search(r"\d{4}", dt):
                raw_candidate = dt.strip()
                iso = _try_parse_date_string(raw_candidate)
                if iso:
                    return iso, raw_candidate
    except Exception:
        pass

    # 5) visible text heuristics (Published / Updated)
    try:
        snippets = []
        for label in ("Published", "published", "Updated", "updated", "Posted", "posted"):
            matches = soup.find_all(string=re.compile(rf"{label}[:\s]", re.I))
            for m in matches:
                s = m.strip()
                if s and len(s) < 300:
                    snippets.append(s)
        candidates = soup.find_all(class_=re.compile(r"(published|publish|pubdate|timestamp|posted|date|update)", re.I))
        for c in candidates:
            txt = c.get_text(" ", strip=True)
            if txt and re.search(r"\d{4}", txt):
                snippets.append(txt)
        for s in snippets:
            iso = _try_parse_date_string(s)
            if iso:
                return iso, s
    except Exception:
        pass

    # 6) raw-html fallback
    if html:
        m = re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:[+\-Z]\d{2}:?\d{2}|Z)?", html)
        if m:
            raw_candidate = m.group(0)
            iso = _try_parse_date_string(raw_candidate)
            if iso:
                return iso, raw_candidate

    return "", ""

# ----- CSV helpers -----
def ensure_csv_header(csv_path: str):
    d = os.path.dirname(csv_path)
    if d and not os.path.exists(d):
        os.makedirs(d, exist_ok=True)
    if not os.path.exists(csv_path) or os.path.getsize(csv_path) == 0:
        with open(csv_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=CSV_HEADER)
            writer.writeheader()
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except Exception:
                pass

def append_metadata_row(csv_path: str, meta: Dict):
    ensure_csv_header(csv_path)
    with open(csv_path, "a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_HEADER)
        writer.writerow({
            "filename": meta.get("filename",""),
            "publication": meta.get("publication",""),
            "url": meta.get("url",""),
            "iso_date": meta.get("iso_date",""),
            "raw_date": meta.get("raw_date",""),
            "byline": meta.get("byline",""),
            "folder": meta.get("folder",""),
        })
        fh.flush()
        try:
            os.fsync(fh.fileno())
        except Exception:
            pass

# ----- Request-based crawler & parser -----
def fetch_candidate_urls_requests(seed_pages: List[str], target_count: int = 250, session: Optional[requests.Session] = None) -> List[str]:
    session = session or requests.Session()
    session.headers.update(HEADERS)
    parsed_base = urlparse(BASE_URL)
    root = f"{parsed_base.scheme}://{parsed_base.netloc}"

    candidates = []
    # sitemap
    sitemap_urls = parse_sitemap_for_urls(BASE_URL, max_urls=8000)
    if sitemap_urls:
        candidates.extend(sitemap_urls)

    to_visit = list(dict.fromkeys(seed_pages))
    visited = set()
    found = []
    depth = 0
    pages_visited = 0
    max_pages = MAX_CRAWL_PAGES
    max_candidates = target_count * MAX_CANDIDATE_MULTIPLIER

    while to_visit and len(found) < max_candidates and pages_visited < max_pages and depth <= BFS_MAX_DEPTH:
        next_level = []
        for u in to_visit:
            if pages_visited >= max_pages:
                break
            if u in visited:
                continue
            visited.add(u)
            pages_visited += 1
            r = fetch(u, session=session)
            if not r:
                continue
            try:
                soup = BeautifulSoup(r.text, "lxml")
            except Exception:
                soup = BeautifulSoup(r.text, "html.parser")
            for a in soup.find_all("a", href=True):
                href = a["href"].strip()
                href = urljoin(u, href)
                if urlparse(href).netloc != urlparse(root).netloc:
                    continue
                href_norm = normalize_url(href)
                if re.search(r"/\d{4}/\d{2}/\d{2}/", href_norm) or "/story/" in href_norm or "/news/" in href_norm or re.search(r"/\d{4}/", href_norm):
                    if href_norm not in found:
                        found.append(href_norm)
                else:
                    rel = (a.get("rel") or [])
                    if re.search(r"(section|category|news|sports|entertainment|page|/page/|archive)", href_norm) and href_norm not in visited and len(next_level) < 5000:
                        next_level.append(href_norm)
                    if "next" in rel or re.search(r"page=\d+|/page/\d+", href_norm):
                        if href_norm not in visited and href_norm not in next_level:
                            next_level.append(href_norm)
            if len(found) >= max_candidates:
                break
        to_visit = next_level
        depth += 1

    combined = []
    seen = set()
    for u in candidates + found:
        if u not in seen:
            seen.add(u)
            combined.append(u)
        if len(combined) >= max_candidates:
            break

    logger.info("Requests crawler returning %d candidate urls (need %d)", len(combined), target_count)
    return combined

def parse_article_requests(url: str, session: Optional[requests.Session] = None, debug: bool = False) -> Optional[Dict]:
    """Parse article using requests + BeautifulSoup. Return dict or None if not article."""
    if not allowed_by_robots(url):
        logger.info("ROBOTS blocks %s", url)
        return None
    s = session or requests.Session()
    s.headers.update(HEADERS)
    r = fetch(url, session=s)
    if not r:
        return None
    html = r.text
    try:
        soup = BeautifulSoup(html, "lxml")
    except Exception:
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
    byline_tags = soup.find_all(class_=re.compile(r"(byline|author|byline-wrap|author-name)", re.I), limit=8)
    if byline_tags:
        texts = [t.get_text(" ", strip=True) for t in byline_tags if t.get_text(strip=True)]
        if texts:
            byline = sorted(texts, key=len, reverse=True)[0]
    else:
        for p in soup.find_all(["p", "div"], limit=12):
            m = re.match(r"^\s*(By|BY)\s+(.{2,160})", p.get_text().strip())
            if m:
                byline = p.get_text(" ", strip=True)
                break
    byline = sanitize_byline(byline)

    # date (robust extraction)
    iso_date, raw_date = extract_dates_from_soup(soup, html=html)

    # body
    article_text = ""
    article_tag = soup.find("article")
    if article_tag:
        ps = article_tag.find_all("p")
        article_text = "\n\n".join([p.get_text(" ", strip=True) for p in ps if p.get_text(strip=True)])
    if not article_text:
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
        logger.debug("SHORT or NO BODY for %s (len=%d).", url, len(article_text))
        if debug:
            debug_dir = os.path.join(OUTPUT_BASE, "debug_html", SITE_FOLDER_NAME)
            os.makedirs(debug_dir, exist_ok=True)
            safe = hashlib.sha1(url.encode("utf-8")).hexdigest()[:12] + ".html"
            try:
                with open(os.path.join(debug_dir, safe), "w", encoding="utf-8") as fh:
                    fh.write("<!-- " + url + " -->\n")
                    fh.write(html)
            except Exception:
                logger.exception("Failed to write debug html for %s", url)
        return None

    return {"title": title, "byline": byline, "iso_date": iso_date, "raw_date": raw_date, "text": article_text, "url": url}

# ----- Playwright-based helpers (optional) -----
def run_playwright_mode(seeds: List[str], target: int, debug: bool):
    if not PLAYWRIGHT_AVAILABLE:
        raise RuntimeError("Playwright is not installed. Install via `pip install playwright` and run `python -m playwright install`.")

    ensure_csv_header(CSV_PATH)
    os.makedirs(SITE_OUTPUT_DIR, exist_ok=True)

    # build fingerprint set from existing files
    existing_fps = set()
    if os.path.exists(SITE_OUTPUT_DIR):
        for root, dirs, files in os.walk(SITE_OUTPUT_DIR):
            for fn in files:
                if not fn.lower().endswith(".txt"):
                    continue
                p = os.path.join(root, fn)
                fp = fingerprint_from_file(p)
                if fp:
                    existing_fps.add(fp)
    logger.info("Loaded %d existing fingerprints", len(existing_fps))

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(user_agent=USER_AGENT, viewport={"width":1280,"height":900})
        page = ctx.new_page()
        collected = 0
        candidate_urls = set()

        # visit seeds to collect links (scroll & click heuristics)
        for seed in seeds:
            try:
                page.goto(seed, timeout=20000)
            except Exception as e:
                logger.debug("Playwright load seed failed %s -> %s", seed, e)
                continue
            # try incremental scrolling
            try:
                for _ in range(8):
                    page.evaluate("window.scrollBy(0, document.body.scrollHeight/4)")
                    time.sleep(0.4)
            except Exception:
                pass
            # try to click common "load more" buttons
            selectors = ["button.load-more", "button.btn-load-more", "a.load-more", "button[data-action='load-more']", "a[rel='next']", "a.next", "a.pagination__next"]
            for sel in selectors:
                try:
                    while True:
                        btn = page.query_selector(sel)
                        if not btn:
                            break
                        btn.click(timeout=5000)
                        time.sleep(0.6)
                except Exception:
                    break
            # collect links
            anchors = page.query_selector_all("a[href]")
            for a in anchors:
                try:
                    href = a.get_attribute("href")
                    if not href:
                        continue
                    absu = urljoin(page.url, href)
                    if urlparse(absu).netloc == urlparse(BASE_URL).netloc:
                        candidate_urls.add(normalize_url(absu))
                except Exception:
                    continue
            time.sleep(0.2)

        # try sitemaps as well (requests-based)
        sitemap_urls = parse_sitemap_for_urls(BASE_URL, max_urls=8000)
        for u in sitemap_urls:
            candidate_urls.add(normalize_url(u))

        # filter article-like
        def is_article_like(u: str):
            return bool(re.search(r"/\d{4}/\d{2}/\d{2}/", u) or "/story/" in u or "/article/" in u or "/news/" in u or re.search(r"/\d{4}/", u))
        article_candidates = [u for u in candidate_urls if is_article_like(u)]
        if len(article_candidates) < target:
            article_candidates = list(candidate_urls)

        logger.info("Playwright: %d article candidates", len(article_candidates))

        for url in tqdm(article_candidates, desc="Playwright articles"):
            if collected >= target:
                break
            if not allowed_by_robots(url):
                logger.debug("ROBOTS blocks %s", url)
                continue
            try:
                page.goto(url, timeout=20000)
            except Exception:
                logger.debug("Failed load article %s", url)
                continue
            time.sleep(0.6)
            html = page.content()
            # parse rendered HTML directly (no re-request)
            try:
                soup = BeautifulSoup(html, "lxml")
            except Exception:
                soup = BeautifulSoup(html, "html.parser")

            # title/byline/body extraction similar to requests parser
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
            byline_tags = soup.find_all(class_=re.compile(r"(byline|author|byline-wrap|author-name)", re.I), limit=8)
            if byline_tags:
                texts = [t.get_text(" ", strip=True) for t in byline_tags if t.get_text(strip=True)]
                if texts:
                    byline = sorted(texts, key=len, reverse=True)[0]
            else:
                for p in soup.find_all(["p", "div"], limit=12):
                    m = re.match(r"^\s*(By|BY)\s+(.{2,160})", p.get_text().strip())
                    if m:
                        byline = p.get_text(" ", strip=True)
                        break
            byline = sanitize_byline(byline)

            # dates (robust)
            iso_date, raw_date = extract_dates_from_soup(soup, html=html)

            # body
            article_text = ""
            article_tag = soup.find("article")
            if article_tag:
                ps = article_tag.find_all("p")
                article_text = "\n\n".join([p.get_text(" ", strip=True) for p in ps if p.get_text(strip=True)])
            if not article_text:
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
                logger.debug("SHORT or NO BODY (Playwright) for %s (len=%d).", url, len(article_text))
                if debug:
                    debug_dir = os.path.join(OUTPUT_BASE, "debug_html", SITE_FOLDER_NAME)
                    os.makedirs(debug_dir, exist_ok=True)
                    safe = hashlib.sha1(url.encode("utf-8")).hexdigest()[:12] + ".html"
                    try:
                        with open(os.path.join(debug_dir, safe), "w", encoding="utf-8") as fh:
                            fh.write("<!-- " + url + " -->\n")
                            fh.write(html)
                    except Exception:
                        logger.exception("Failed to write debug html for %s", url)
                continue

            fp = fingerprint_from_title_and_text(title, article_text)
            if fp in existing_fps:
                logger.debug("DUP_FP skipping %s", url)
                continue

            # write article file
            iso_date_use = iso_date or now_iso_z()
            datepart = iso_date_use.split("T")[0]
            slug = slugify(title) or "article"
            urlhash = hashlib.sha1(normalize_url(url).encode("utf-8")).hexdigest()[:8]
            filename = safe_filename(f"{datepart}_{slug[:80]}_{urlhash}.txt")
            filepath = os.path.join(SITE_OUTPUT_DIR, filename)
            byline_line = f"visible_class:byline:{byline}" if byline else "visible_class:byline:"
            text_to_write = (
                f"Title: '{title}'\n"
                f"BylineMatch: {byline_line}\n"
                f"Date (ISO): {iso_date or ''}\n"
                f"Date (raw): {raw_date or ''}\n"
                f"Source URL: {url}\n\n"
                f"{article_text}\n"
            )
            try:
                with open(filepath, "w", encoding="utf-8") as fh:
                    fh.write(text_to_write)
                    fh.flush()
                    try:
                        os.fsync(fh.fileno())
                    except Exception:
                        pass
                logger.info("WROTE: %s", filepath)
            except Exception:
                logger.exception("WRITE FAIL for %s", filepath)
                continue

            meta = {
                "filename": filename,
                "publication": PUBLICATION,
                "url": url,
                "iso_date": iso_date or "",
                "raw_date": raw_date or "",
                "byline": byline or "",
                "folder": SITE_FOLDER_NAME,
            }
            append_metadata_row(CSV_PATH, meta)
            existing_fps.add(fp)
            collected += 1

        browser.close()
    logger.info("Playwright mode finished; collected %d", collected)

# ----- Main process using requests -----
def run_requests_mode(seeds: List[str], target: int, debug: bool):
    ensure_csv_header(CSV_PATH)
    os.makedirs(SITE_OUTPUT_DIR, exist_ok=True)

    # build fingerprint set from existing files
    existing_fps = set()
    if os.path.exists(SITE_OUTPUT_DIR):
        for root, dirs, files in os.walk(SITE_OUTPUT_DIR):
            for fn in files:
                if fn.lower().endswith(".txt"):
                    path = os.path.join(root, fn)
                    fp = fingerprint_from_file(path)
                    if fp:
                        existing_fps.add(fp)
    logger.info("Loaded %d existing fingerprints", len(existing_fps))

    session = requests.Session()
    session.headers.update(HEADERS)

    candidates = fetch_candidate_urls_requests(seeds, target_count=target, session=session)
    logger.info("Got %d candidates", len(candidates))

    saved = 0
    skipped_dup = 0
    pbar = tqdm(candidates, desc="Parsing usatoday", unit="url")
    for url in pbar:
        if saved >= target:
            break
        if not allowed_by_robots(url):
            logger.debug("ROBOTS blocks %s", url)
            continue
        parsed = parse_article_requests(url, session=session, debug=debug)
        if not parsed:
            continue
        fp = fingerprint_from_title_and_text(parsed.get("title",""), parsed.get("text",""))
        if fp in existing_fps:
            logger.debug("DUP_FP skip %s", url)
            skipped_dup += 1
            continue
        iso_date = parsed.get("iso_date") or now_iso_z()
        datepart = iso_date.split("T")[0]
        slug = slugify(parsed.get("title","")) or "article"
        urlhash = hashlib.sha1(normalize_url(url).encode("utf-8")).hexdigest()[:8]
        filename = safe_filename(f"{datepart}_{slug[:80]}_{urlhash}.txt")
        filepath = os.path.join(SITE_OUTPUT_DIR, filename)
        byline_line = f"visible_class:byline:{parsed.get('byline','')}" if parsed.get("byline") else "visible_class:byline:"
        text_to_write = (
            f"Title: '{parsed.get('title','')}'\n"
            f"BylineMatch: {byline_line}\n"
            f"Date (ISO): {parsed.get('iso_date','')}\n"
            f"Date (raw): {parsed.get('raw_date','')}\n"
            f"Source URL: {url}\n\n"
            f"{parsed.get('text','')}\n"
        )
        try:
            with open(filepath, "w", encoding="utf-8") as fh:
                fh.write(text_to_write)
                fh.flush()
                try:
                    os.fsync(fh.fileno())
                except Exception:
                    pass
            logger.info("WROTE FILE: %s", filepath)
        except Exception:
            logger.exception("WRITE FAIL for %s", filepath)
            continue
        meta = {
            "filename": filename,
            "publication": PUBLICATION,
            "url": url,
            "iso_date": parsed.get("iso_date",""),
            "raw_date": parsed.get("raw_date",""),
            "byline": parsed.get("byline",""),
            "folder": SITE_FOLDER_NAME,
        }
        append_metadata_row(CSV_PATH, meta)
        existing_fps.add(fp)
        saved += 1
        pbar.set_postfix(saved=saved)
    logger.info("Requests mode finished; collected %d new articles (skipped %d duplicates)", saved, skipped_dup)

# ----- CLI -----
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", "-t", type=int, default=1000, help="articles to collect (default 1000)")
    parser.add_argument("--playwright", action="store_true", help="use Playwright (browser) for rendering & clicking")
    parser.add_argument("--debug", action="store_true", help="save debug HTML for short pages")
    parser.add_argument("--seed", action="append", help="add a seed page (can be passed multiple times)")
    args = parser.parse_args()

    default_seeds = [
        BASE_URL,
        urljoin(BASE_URL, "news/"),
        urljoin(BASE_URL, "sports/"),
        urljoin(BASE_URL, "entertainment/"),
        urljoin(BASE_URL, "world/"),
        urljoin(BASE_URL, "business/"),
    ]
    seeds = args.seed or default_seeds

    if args.playwright:
        if not PLAYWRIGHT_AVAILABLE:
            logger.error("Playwright not available in this environment. Install playwright and run `python -m playwright install`.")
            return
        run_playwright_mode(seeds, target=args.target, debug=args.debug)
    else:
        run_requests_mode(seeds, target=args.target, debug=args.debug)

if __name__ == "__main__":
    main()
