#!/usr/bin/env python3
"""
convert_local_htmls_to_txt.py

Convert downloaded local HTML files into text files for "local_papers".

Input dir (hardcoded): /Users/sofiagiannuzzi/Desktop/text_analysis_code/regular_local_HTML
Output dir (hardcoded): /Users/sofiagiannuzzi/Desktop/text_analysis_code/output/regular_articles/local_papers
CSV index: /Users/sofiagiannuzzi/Desktop/text_analysis_code/output/articles_index.csv

Filename format:
  YYYY-MM-DD_slugified-title_ffffffff.txt
where ffffffff is first 8 hex of sha1(URL or content)

Usage:
  python3 convert_local_htmls_to_txt.py

Dependencies:
  pip install beautifulsoup4 python-dateutil
"""
import csv
import hashlib
import os
import re
import sys
from datetime import timezone
from pathlib import Path
from typing import Tuple, Optional

from bs4 import BeautifulSoup
from dateutil import parser as dtparser

# --- Configuration (paths are absolute per your request) ---
INPUT_DIR = Path("/Users/sofiagiannuzzi/Desktop/text_analysis_code/regular_local_HTML")
OUT_BASE = Path("/Users/sofiagiannuzzi/Desktop/text_analysis_code/output")
OUT_FOLDER = OUT_BASE / "regular_articles" / "local_papers"
INDEX_CSV = OUT_BASE / "articles_index.csv"

PUBLICATION_NAME = "LocalPapers"   # CSV "publication" column
CSV_FOLDER_VALUE = "regular_articles/local_papers"

MIN_BODY_CHARS = 80
# regexes for byline detection
BYLINE_CLASS_RE = re.compile(r"(byline|author|credit|by[-_\s]?line)", re.I)
BYLINE_ID_RE = re.compile(r"(byline|author|credit|by[-_\s]?line)", re.I)
# date patterns fallback
PUBLISHED_META_NAMES = [
    ("meta", {"property": "article:published_time"}),
    ("meta", {"name": "pubdate"}),
    ("meta", {"name": "publish-date"}),
    ("meta", {"name": "date"}),
    ("meta", {"itemprop": "datePublished"}),
    ("meta", {"name": "DC.date.issued"}),
]
# common article body class candidates
BODY_CLASS_CANDIDATES = [
    r"article-body", r"entry-content", r"story-body", r"article__body", r"gnt_ar_b",
    r"article-body__content", r"article-content", r"story-content", r"article-main"
]

# --- Helpers ---


def slugify(text: str, maxlen: int = 140) -> str:
    if not text:
        return "untitled"
    text = text.strip().lower()
    # remove characters we don't want
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"\s+", "-", text)
    text = re.sub(r"-{2,}", "-", text)
    return text[:maxlen].strip("-")


def first_8_sha1(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:8]


def parse_date_iso(raw: Optional[str]) -> Tuple[Optional[str], str]:
    """
    Return (iso_date_or_None, raw_string)
    Ensures returned ISO has timezone; if none present, attach +00:00.
    """
    if not raw:
        return None, ""
    try:
        dt = dtparser.parse(raw, fuzzy=True)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        iso = dt.isoformat()
        return iso, raw
    except Exception:
        return None, raw


def find_byline(soup: BeautifulSoup) -> Tuple[str, str]:
    """
    Returns (byline_text, match_description)
    match_description examples:
      - "jsonld:author:Name"
      - "meta:author:Name"
      - "visible_class:byline:Full byline text"
      - "visible_id:byline:Full byline text"
      - "fallback:By Name"
    """
    # 1) JSON-LD author
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            import json

            obj = json.loads(script.string or "{}")
            if isinstance(obj, dict):
                author = obj.get("author") or obj.get("creator")
                if author:
                    if isinstance(author, dict) and author.get("name"):
                        return author.get("name").strip(), f"jsonld:author:{author.get('name').strip()}"
                    if isinstance(author, list) and author:
                        a0 = author[0]
                        if isinstance(a0, dict) and a0.get("name"):
                            return a0.get("name").strip(), f"jsonld:author:{a0.get('name').strip()}"
                        if isinstance(a0, str):
                            return a0.strip(), f"jsonld:author:{a0.strip()}"
                    if isinstance(author, str):
                        return author.strip(), f"jsonld:author:{author.strip()}"
        except Exception:
            continue

    # 2) meta name author
    meta = soup.find("meta", attrs={"name": "author"})
    if meta and meta.get("content"):
        return meta.get("content").strip(), f"meta:author:{meta.get('content').strip()}"

    # 3) elements whose class matches BYLINE_CLASS_RE
    el = soup.find(attrs={"class": BYLINE_CLASS_RE})
    if el:
        text = " ".join(el.stripped_strings)
        return text, f"visible_class:{':'.join(el.get('class')[:1] if el.get('class') else ['byline'])}:{text}"

    # 4) elements whose id matches BYLINE_ID_RE
    el = soup.find(attrs={"id": BYLINE_ID_RE})
    if el:
        text = " ".join(el.stripped_strings)
        return text, f"visible_id:{el.get('id')}:{text}"

    # 5) small heuristic: look for "By <Name>" near top
    body_top = soup.get_text(" ", strip=True)[:600]
    m = re.search(r"(By\s+[A-Z][\w\.\-'\s,]{2,120})", body_top)
    if m:
        t = m.group(1).strip()
        return t, f"fallback:{t}"

    return "", "none"


def find_date(soup: BeautifulSoup) -> Tuple[Optional[str], str]:
    # 1) JSON-LD
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            import json

            obj = json.loads(script.string or "{}")
            if isinstance(obj, dict):
                for key in ("datePublished", "dateCreated", "dateModified", "date"):
                    if obj.get(key):
                        iso, raw = parse_date_iso(str(obj.get(key)))
                        if iso:
                            return iso, str(obj.get(key))
        except Exception:
            continue

    # 2) meta property article:published_time etc
    for tag_args in PUBLISHED_META_NAMES:
        t = soup.find(*tag_args)
        if t and t.get("content"):
            iso, raw = parse_date_iso(t.get("content"))
            if iso:
                return iso, t.get("content")

    # 3) time tag
    t = soup.find("time")
    if t:
        d = t.get("datetime") or t.get_text(" ", strip=True)
        iso, raw = parse_date_iso(d)
        if iso:
            return iso, raw

    # 4) fallback: try to find "Published" or "Posted" in the page text near top
    text = soup.get_text(" ", strip=True)[:2000]
    m = re.search(r"(Published|Posted)[:\s]+\b(.{6,80}?)\b(?=By\s|$)", text, re.I)
    if m:
        cand = m.group(2).strip()
        iso, raw = parse_date_iso(cand)
        if iso:
            return iso, cand

    return None, ""


def find_url(soup: BeautifulSoup, local_path: Path) -> str:
    # Try canonical link
    link = soup.find("link", rel="canonical")
    if link and link.get("href"):
        return link.get("href").strip()
    # Open Graph URL
    og = soup.find("meta", property="og:url")
    if og and og.get("content"):
        return og.get("content").strip()
    # fallback: maybe original file contains a comment with URL or meta
    # otherwise fallback to file:// path
    return f"file://{local_path.resolve()}"


def extract_body(soup: BeautifulSoup) -> str:
    # prefer <article>
    article = soup.find("article")
    if article:
        paras = [p.get_text(" ", strip=True) for p in article.find_all("p")]
        body = "\n\n".join(p for p in paras if p)
        if len(body) >= MIN_BODY_CHARS:
            return body

    # try candidate classes
    for cls_pattern in BODY_CLASS_CANDIDATES:
        node = soup.find(attrs={"class": re.compile(cls_pattern, re.I)})
        if node:
            paras = [p.get_text(" ", strip=True) for p in node.find_all("p")]
            body = "\n\n".join(p for p in paras if p)
            if len(body) >= MIN_BODY_CHARS:
                return body

    # final fallback: all <p> tags
    paras = [p.get_text(" ", strip=True) for p in soup.find_all("p")]
    body = "\n\n".join(p for p in paras if p)
    return body


# --- Main processing ---


def process_file(path: Path) -> Optional[dict]:
    try:
        html = path.read_text(encoding="utf-8", errors="replace")
    except Exception as e:
        print(f"ERROR reading {path}: {e}", file=sys.stderr)
        return None

    soup = BeautifulSoup(html, "html.parser")

    title = ""
    h1 = soup.find("h1")
    if h1 and h1.get_text(strip=True):
        title = h1.get_text(" ", strip=True)
    else:
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og.get("content").strip()
        elif soup.title and soup.title.string:
            title = soup.title.string.strip()

    byline_text, byline_match = find_byline(soup)
    iso_date, raw_date = find_date(soup)
    url = find_url(soup, path)
    body = extract_body(soup)

    if not body or len(body) < MIN_BODY_CHARS:
        # skip short/no-body files
        return None

    # prepare filename
    date_part = iso_date[:10] if iso_date else None
    slug = slugify(title)
    # choose hash seed: prefer URL if it's an http(s) url, else use content
    hash_seed = url if url.startswith("http") else (url + path.name)
    h = first_8_sha1(hash_seed)
    fname = (f"{date_part}_" if date_part else "") + f"{slug}_{h}.txt"

    # Build output path
    out_path = OUT_FOLDER / fname

    # ensure unique
    i = 1
    while out_path.exists():
        out_path = OUT_FOLDER / f"{(date_part + '_' if date_part else '')}{slug}_{h}_{i}.txt"
        i += 1

    # Write file
    OUT_FOLDER.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        f.write(f"Title: {title}\n")
        f.write(f"BylineMatch: {byline_match}\n")
        f.write(f"Date (ISO): {iso_date or ''}\n")
        f.write(f"Date (raw): {raw_date or ''}\n")
        f.write(f"Source URL: {url}\n\n")
        f.write(body.strip() + "\n")

    # Return metadata for CSV
    return {
        "filename": out_path.name,
        "publication": PUBLICATION_NAME,
        "url": url,
        "iso_date": iso_date or "",
        "raw_date": raw_date or "",
        "byline": byline_text or "",
        "folder": CSV_FOLDER_VALUE
    }


def append_to_index(row: dict):
    new_file = not INDEX_CSV.exists()
    INDEX_CSV.parent.mkdir(parents=True, exist_ok=True)
    with INDEX_CSV.open("a", newline="", encoding="utf-8") as csvf:
        fieldnames = ["filename", "publication", "url", "iso_date", "raw_date", "byline", "folder"]
        writer = csv.DictWriter(csvf, fieldnames=fieldnames)
        if new_file:
            writer.writeheader()
        writer.writerow(row)


def main():
    if not INPUT_DIR.exists():
        print(f"Input directory not found: {INPUT_DIR}", file=sys.stderr)
        sys.exit(1)

    files = sorted([p for p in INPUT_DIR.iterdir() if p.is_file() and p.suffix.lower() in (".html", ".htm")])
    if not files:
        print("No HTML files found in", INPUT_DIR)
        return

    saved = 0
    skipped = 0
    for p in files:
        meta = process_file(p)
        if not meta:
            skipped += 1
            continue
        append_to_index(meta)
        saved += 1
        print(f"SAVED: {OUT_FOLDER / meta['filename']}  (byline='{meta['byline']}' url={meta['url']})")

    print(f"Done. Saved: {saved}. Skipped: {skipped}. Index: {INDEX_CSV}")

if __name__ == "__main__":
    main()
