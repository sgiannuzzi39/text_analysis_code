# scraper.py
"""
Enhanced scraper with verbose skip logging, debug HTML saving, deeper crawling and
per-site seed handling to increase candidate discovery.
"""

import os
import re
import csv
import time
import hashlib
import logging
from typing import List, Optional, Dict, Set
from datetime import datetime
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from dateutil import parser as date_parser
from tqdm import tqdm
import xml.etree.ElementTree as ET
import urllib.robotparser

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

USER_AGENT = "Mozilla/5.0 (compatible; NewsScraper/1.0; +https://example.com/bot)"
HEADERS = {"User-Agent": USER_AGENT}
REQUEST_TIMEOUT = 15
DELAY_BETWEEN_REQUESTS = 0.8

# --- More aggressive defaults (tweak as needed) ---
MAX_CRAWL_PAGES = 20000
MAX_CANDIDATE_MULTIPLIER = 8
BFS_MAX_DEPTH = 6

CSV_HEADER = ["filename", "publication", "url", "iso_date", "raw_date", "byline", "folder"]

# helper functions (same as before)
def slugify(s: str, maxlen: int = 140) -> str:
    s = (s or "").strip().lower()
    s = re.sub(r"[^\w\s-]", "", s)
    s = re.sub(r"[-\s]+", "-", s)
    return s[:maxlen].strip("-_")

def safe_filename(s: str) -> str:
    s = re.sub(r'[\\/:"*?<>|]+', "", s)
    return s

def now_iso_z() -> str:
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"

def fetch(url: str, session: requests.Session = None) -> Optional[requests.Response]:
    s = session or requests
    try:
        resp = s.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        time.sleep(DELAY_BETWEEN_REQUESTS)
        return resp
    except Exception as e:
        logger.debug("fetch error for %s: %s", url, e)
        return None

def normalize_url(u: str) -> str:
    p = urlparse(u)
    return p._replace(query="", fragment="").geturl()

def is_same_domain(base: str, link: str) -> bool:
    try:
        return urlparse(base).netloc == urlparse(link).netloc
    except Exception:
        return False

def allowed_by_robots(url: str, user_agent: str = USER_AGENT) -> bool:
    parsed = urlparse(url)
    root = f"{parsed.scheme}://{parsed.netloc}"
    robots_url = urljoin(root, "/robots.txt")
    rp = urllib.robotparser.RobotFileParser()
    try:
        rp.set_url(robots_url)
        rp.read()
        return rp.can_fetch(user_agent, url)
    except Exception:
        return True

# byline sanitization
AI_BYLINE_PATTERNS = [
    r"reporter\s+assisted\s+by\s+AI",
    r"AI-assisted\s+reporter",
    r"assisted\s+by\s+AI",
    r"AI\s+assisted",
    r"assisted\s+by\s+Artificial\s+Intelligence",
    r"with\s+the\s+assistance\s+of\s+AI",
    r"with\s+the\s+assistance\s+of\s+Artificial\s+Intelligence",
]
AI_BYLINE_RE = re.compile(r"(?i)(" + r"|".join(AI_BYLINE_PATTERNS) + r")")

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

# sitemap parsing (same)
def parse_sitemap_for_urls(base_url: str, sitemap_paths=None, max_urls=2000) -> List[str]:
    try:
        parsed = urlparse(base_url)
        domain_root = f"{parsed.scheme}://{parsed.netloc}"
        candidates = sitemap_paths or ["/sitemap.xml", "/sitemap_index.xml", "/robots.txt"]
        urls = []
        for c in candidates:
            candidate_url = urljoin(domain_root, c)
            r = fetch(candidate_url)
            if not r:
                continue
            if c.endswith("robots.txt"):
                for line in r.text.splitlines():
                    if line.strip().lower().startswith("sitemap:"):
                        sm = line.split(":", 1)[1].strip()
                        sr = fetch(sm)
                        if not sr:
                            continue
                        try:
                            root = ET.fromstring(sr.content)
                        except Exception:
                            continue
                        for url_el in root.findall(".//{http://www.sitemaps.org/schemas/sitemap/0.9}url"):
                            loc = url_el.find("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")
                            if loc is not None and domain_root in loc.text:
                                urls.append(loc.text)
            else:
                try:
                    root = ET.fromstring(r.content)
                except Exception:
                    continue
                for url_el in root.findall(".//{http://www.sitemaps.org/schemas/sitemap/0.9}url"):
                    loc = url_el.find("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")
                    if loc is not None and domain_root in loc.text:
                        urls.append(loc.text)
                for sm_el in root.findall(".//{http://www.sitemaps.org/schemas/sitemap/0.9}sitemap"):
                    loc = sm_el.find("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")
                    if loc is not None:
                        sr = fetch(loc.text)
                        if not sr:
                            continue
                        try:
                            root2 = ET.fromstring(sr.content)
                        except Exception:
                            continue
                        for url_el in root2.findall(".//{http://www.sitemaps.org/schemas/sitemap/0.9}url"):
                            loc2 = url_el.find("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")
                            if loc2 is not None and domain_root in loc2.text:
                                urls.append(loc2.text)
            if len(urls) >= max_urls:
                break
        seen = set()
        out = []
        for u in urls:
            if u not in seen:
                seen.add(u)
                out.append(u)
        return out[:max_urls]
    except Exception:
        return []

# fingerprinting
def fingerprint_from_title_and_text(title: str, text: str, chars: int = 500) -> str:
    key = (title or "").strip()[:300] + "\n" + (text or "")[:chars]
    return hashlib.sha1(key.encode("utf-8")).hexdigest()

def fingerprint_from_file(filepath: str) -> Optional[str]:
    try:
        with open(filepath, "r", encoding="utf-8") as fh:
            content = fh.read()
        m = re.search(r"^Title:\s*'(?P<title>.*?)'\s*$", content, flags=re.MULTILINE)
        parts = content.split("\n\n", 1)
        body = parts[1].strip() if len(parts) >= 2 else content
        title = m.group("title") if m else ""
        return fingerprint_from_title_and_text(title, body)
    except Exception:
        return None

# CSV helpers
def ensure_csv_header(csv_path: str):
    dirname = os.path.dirname(csv_path)
    if dirname and not os.path.exists(dirname):
        os.makedirs(dirname, exist_ok=True)
    if not os.path.exists(csv_path) or os.path.getsize(csv_path) == 0:
        try:
            with open(csv_path, "w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=CSV_HEADER)
                writer.writeheader()
                fh.flush()
                try:
                    os.fsync(fh.fileno())
                except Exception:
                    pass
            logger.info("Created CSV header at %s", csv_path)
        except Exception:
            logger.exception("Failed to create CSV header at %s", csv_path)

def append_metadata_row(csv_path: str, meta: Dict):
    try:
        ensure_csv_header(csv_path)
        with open(csv_path, "a", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=CSV_HEADER)
            writer.writerow({
                "filename": meta.get("filename", ""),
                "publication": meta.get("publication", ""),
                "url": meta.get("url", ""),
                "iso_date": meta.get("iso_date", ""),
                "raw_date": meta.get("raw_date", ""),
                "byline": meta.get("byline", ""),
                "folder": meta.get("folder", ""),
            })
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except Exception:
                pass
        logger.info("Appended metadata for %s", meta.get("filename"))
    except Exception:
        logger.exception("Failed to append metadata to %s", csv_path)

# debug HTML saving
def save_debug_html(site_folder: str, url: str, html: str):
    debug_dir = os.path.join(site_folder, "..", "..", "debug_html", os.path.basename(site_folder))
    os.makedirs(debug_dir, exist_ok=True)
    # create safe filename from url
    h = hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
    fn = safe_filename(f"{h}.html")
    path = os.path.join(debug_dir, fn)
    try:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(f"<!-- source: {url} -->\n")
            fh.write(html)
        logger.info("Saved debug html: %s", path)
    except Exception:
        logger.exception("Failed saving debug html for %s", url)

# Core site scraper
class SiteScraper:
    def __init__(self, site_config: Dict, output_base: str, csv_path: str,
                 shared_fingerprints: Set[str], session: Optional[requests.Session] = None, debug: bool = False):
        self.config = site_config
        self.output_base = output_base
        self.csv_path = csv_path
        self.session = session or requests.Session()
        self.session.headers.update(HEADERS)
        self.shared_fingerprints = shared_fingerprints
        self.debug = debug
        self.seen_urls_local: Set[str] = set()
        self.site_folder = os.path.join(output_base, "regular_articles", site_config["domain_folder"])
        os.makedirs(self.site_folder, exist_ok=True)

        # optional seeds from config (helps find more candidate article listings)
        self.seeds = site_config.get("seed_pages", [self.config["base_url"]])

    def ensure_csv_header(self):
        ensure_csv_header(self.csv_path)

    def save_metadata_row(self, meta: Dict):
        append_metadata_row(self.csv_path, meta)

    def already_seen(self, url: str) -> bool:
        return normalize_url(url) in self.seen_urls_local

    def mark_seen_url(self, url: str):
        self.seen_urls_local.add(normalize_url(url))

    def fetch_candidate_urls(self, target_count: int = 250) -> List[str]:
        base = self.config["base_url"]
        parsed_base = urlparse(base)
        root = f"{parsed_base.scheme}://{parsed_base.netloc}"

        # attempt sitemap first
        urls = []
        logger.info("[%s] Trying sitemap", self.config["name"])
        sitemap_urls = parse_sitemap_for_urls(root, max_urls=8000)
        if sitemap_urls:
            logger.info("[%s] sitemap provided %d urls", self.config["name"], len(sitemap_urls))
            urls.extend(sitemap_urls)

        # BFS crawl seeded from the specified seed pages (not only root)
        logger.info("[%s] Starting BFS crawl (seeds: %d)", self.config["name"], len(self.seeds))
        to_visit = list(self.seeds)
        visited = set()
        found = []
        depth = 0
        pages_visited = 0
        max_pages = MAX_CRAWL_PAGES
        max_candidates = target_count * MAX_CANDIDATE_MULTIPLIER

        while to_visit and (len(found) < max_candidates) and (pages_visited < max_pages) and depth <= BFS_MAX_DEPTH:
            next_level = []
            for u in to_visit:
                if pages_visited >= max_pages:
                    break
                if u in visited:
                    continue
                visited.add(u)
                pages_visited += 1
                r = fetch(u, session=self.session)
                if not r:
                    continue
                html = r.text
                try:
                    soup = BeautifulSoup(html, "lxml")
                except Exception:
                    soup = BeautifulSoup(html, "html.parser")
                for a in soup.find_all("a", href=True):
                    href = a["href"].strip()
                    href = urljoin(u, href)
                    if not is_same_domain(root, href):
                        continue
                    href_norm = normalize_url(href)
                    # heuristics for article url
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
        for u in urls + found:
            if u not in seen:
                seen.add(u)
                combined.append(u)
            if len(combined) >= max_candidates:
                break

        logger.info("[%s] Returning %d candidate urls (need %d)", self.config["name"], len(combined), target_count)
        return combined

    def parse_article(self, url: str) -> Optional[Dict]:
        if not allowed_by_robots(url):
            logger.info("SKIP (ROBOTS): %s", url)
            return None
        r = fetch(url, session=self.session)
        if not r:
            logger.info("SKIP (FETCH_FAIL): %s", url)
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
        byline_tags = soup.find_all(class_=re.compile(r"(byline|author)", re.I))
        if byline_tags:
            bt = [t.get_text(" ", strip=True) for t in byline_tags if t.get_text(strip=True)]
            if bt:
                byline = sorted(bt, key=len, reverse=True)[0]
        else:
            top = soup.find_all(["p", "div"], limit=12)
            for t in top:
                m = re.match(r"^\s*(By|BY)\s+(.{2,120})", t.get_text().strip())
                if m:
                    byline = t.get_text(" ", strip=True)
                    break
        byline = sanitize_byline(byline)

        # date
        raw_date = ""
        iso_date = ""
        meta_date = soup.find("meta", property="article:published_time")
        if not meta_date:
            meta_date = soup.find("meta", attrs={"name": "ptime"}) or soup.find("meta", attrs={"name":"pubdate"}) or soup.find("meta", attrs={"itemprop":"datePublished"})
        if meta_date and meta_date.get("content"):
            raw_date = meta_date["content"].strip()
        else:
            time_tag = soup.find("time")
            if time_tag:
                raw_date = time_tag.get("datetime") or time_tag.get_text(strip=True)
        if raw_date:
            try:
                dt = date_parser.parse(raw_date)
                iso_date = dt.isoformat() if dt.tzinfo else dt.replace(microsecond=0).isoformat() + "Z"
            except Exception:
                iso_date = ""

        # body
        article_text = ""
        article_tag = soup.find("article")
        if article_tag:
            ps = article_tag.find_all("p")
            article_text = "\n\n".join([p.get_text(" ", strip=True) for p in ps if p.get_text(strip=True)])
        if not article_text:
            candidates = soup.find_all(class_=re.compile(r"(article|story|entry).*body|content|article-body|story-body|articleBody|entry-content", re.I))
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

        # if body too short, save debug html (if debug) and skip
        if not article_text or len(article_text) < 200:
            logger.info("SKIP (SHORT): %s (len=%d)", url, len(article_text))
            if self.debug:
                save_debug_html(self.site_folder, url, html)
            return None

        return {
            "title": title or "",
            "byline": byline or "",
            "iso_date": iso_date or "",
            "raw_date": raw_date or "",
            "text": article_text.strip(),
            "url": url,
        }

    def write_article_file(self, parsed: Dict) -> Optional[str]:
        title = parsed.get("title", "")
        iso_date = parsed.get("iso_date", "") or now_iso_z()
        raw_date = parsed.get("raw_date", "") or iso_date
        byline = parsed.get("byline", "")
        content = parsed.get("text", "")
        url = parsed.get("url", "")

        datepart = iso_date.split("T")[0] if iso_date else datetime.utcnow().strftime("%Y-%m-%d")
        slug = slugify(title) or "article"
        urlhash = hashlib.sha1(normalize_url(url).encode("utf-8")).hexdigest()[:8]
        filename = safe_filename(f"{datepart}_{slug[:80]}_{urlhash}.txt")
        filepath = os.path.join(self.site_folder, filename)

        if os.path.exists(filepath):
            logger.info("SKIP (FILE_EXISTS): %s", filepath)
            return None

        byline_line = f"visible_class:byline:{byline}" if byline else "visible_class:byline:"
        text_to_write = (
            f"Title: '{title}'\n"
            f"BylineMatch: {byline_line}\n"
            f"Date (ISO): {iso_date}\n"
            f"Date (raw): {raw_date}\n"
            f"Source URL: {url}\n\n"
            f"{content}\n"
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
            return filename
        except Exception:
            logger.exception("WRITE_FAIL for %s", filepath)
            return None

    def collect(self, max_articles: int = 250) -> int:
        # ensure csv header
        self.ensure_csv_header()

        candidates = self.fetch_candidate_urls(max_articles)
        logger.info("[%s] parsing %d candidates (need %d)", self.config["name"], len(candidates), max_articles)

        saved = 0
        pbar = tqdm(candidates, desc=f"Parsing {self.config['name']}", unit="url")
        for url in pbar:
            if saved >= max_articles:
                break
            if self.already_seen(url):
                logger.debug("SKIP (ALREADY_SEEN): %s", url)
                continue
            parsed = self.parse_article(url)
            if not parsed:
                # parse_article logs reason
                self.mark_seen_url(url)
                continue
            fp = fingerprint_from_title_and_text(parsed.get("title", ""), parsed.get("text", ""))
            if fp in self.shared_fingerprints:
                logger.info("SKIP (DUPLICATE_FP): %s", url)
                self.mark_seen_url(url)
                continue
            filename = self.write_article_file(parsed)
            if not filename:
                self.mark_seen_url(url)
                continue
            meta = {
                "filename": filename,
                "publication": self.config.get("name", ""),
                "url": parsed.get("url", ""),
                "iso_date": parsed.get("iso_date", ""),
                "raw_date": parsed.get("raw_date", ""),
                "byline": parsed.get("byline", ""),
                "folder": self.config.get("domain_folder", ""),
            }
            self.save_metadata_row(meta)
            self.shared_fingerprints.add(fp)
            self.mark_seen_url(url)
            saved += 1
            pbar.set_postfix(saved=saved)
        logger.info("[%s] collected %d new articles", self.config["name"], saved)
        return saved
