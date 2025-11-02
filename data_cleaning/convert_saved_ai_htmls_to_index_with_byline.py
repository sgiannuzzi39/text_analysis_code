#!/usr/bin/env python3
"""
convert_saved_ai_htmls_to_index_with_byline.py

Convert manually-saved HTML pages into TXT files when AI byline/metadata/body indicates AI assistance,
and produce a CSV index matching the format of articles_index_cleaned.csv:
filename,publication,url,iso_date,raw_date,byline,folder

Usage:
    python3 convert_saved_ai_htmls_to_index_with_byline.py --in AI_assisted_HTML --out /Users/sofiagiannuzzi/Desktop/text_analysis_code/output
"""
from pathlib import Path
import re
import csv
import json
import argparse
from bs4 import BeautifulSoup
from dateutil import parser as dtparser
from urllib.parse import urlparse

# ----- Config -----
AI_VARIANTS = [
    r"reporter\s+assisted\s+by\s+ai",
    r"reporter\s+assisted\s+by\s+a\.?i\.?",
    r"reporter\s+assisted\s+with\s+ai",
    r"assisted\s+by\s+ai",
    r"assisted\s+with\s+ai",
    r"\bai-assisted\b",
    r"\ba\.?i\.?\b.*assisted",  # A.I. assisted
]
AI_PATTERN = re.compile("|".join(AI_VARIANTS), re.I)

MIN_BODY_LEN = 40  # lower threshold to accept shorter saved pages

# Publication inference mapping from domain -> nice name
PUB_DOMAIN_MAP = {
    "usatoday.com": "USA Today",
    "www.usatoday.com": "USA Today",
    "patriotledger.com": "The Patriot Ledger",
    "www.patriotledger.com": "The Patriot Ledger",
    "capecodtimes.com": "Cape Cod Times",
    "www.capecodtimes.com": "Cape Cod Times",
    "metrowestdailynews.com": "MetroWest Daily News",
    "www.metrowestdailynews.com": "MetroWest Daily News",
    "telegram.com": "Worcester Telegram & Gazette",
    "www.telegram.com": "Worcester Telegram & Gazette",
    "southcoasttoday.com": "SouthCoast Today",
    "www.southcoasttoday.com": "SouthCoast Today",
    "wickedlocal.com": "Wicked Local",
    "www.wickedlocal.com": "Wicked Local",
    "enterprisenews.com": "The Enterprise",
    "www.enterprisenews.com": "The Enterprise",
    "fayobserver.com": "The Fayetteville Observer",
    "www.fayobserver.com": "The Fayetteville Observer",
    "providencejournal.com": "The Providence Journal",
    "www.providencejournal.com": "The Providence Journal",
    "milforddailynews.com": "Milford Daily News",
    "www.milforddailynews.com": "Milford Daily News",
    "heraldnews.com": "The Herald News",
    "www.heraldnews.com": "The Herald News",
    "tauntongazette.com": "Taunton Daily Gazette",
    "www.tauntongazette.com": "Taunton Daily Gazette",
    # fallback handled below
}

# Target folder label for CSV
CSV_FOLDER_LABEL = "regular_articles/ai_assisted"

# ----- Helpers -----
def safe_filename(s: str, maxlen: int = 140) -> str:
    s = (s or "").strip()
    s = re.sub(r'[\\/:"*?<>|]+', '', s)
    s = re.sub(r'\s+', '_', s)
    return (s[:maxlen] or "untitled")

def parse_date_try(raw: str):
    if not raw:
        return None
    if isinstance(raw, (list, tuple)):
        raw = raw[0]
    try:
        dt = dtparser.parse(raw, fuzzy=True)
        # return ISO format (with timezone if present)
        return dt.isoformat()
    except Exception:
        return None

def extract_jsonld_candidates(soup):
    results = []
    for script in soup.find_all("script", type="application/ld+json"):
        raw = script.string
        if not raw:
            continue
        try:
            obj = json.loads(raw)
        except Exception:
            # try to find embedded JSON object inside script
            m = re.search(r'({.*})', raw, re.S)
            if not m:
                continue
            try:
                obj = json.loads(m.group(1))
            except Exception:
                continue
        results.append(obj)
    return results

def find_ai_in_jsonld(jsonld_objs):
    """
    Search JSON-LD structures for author/byline fields that contain AI phrase.
    """
    for obj in jsonld_objs:
        items = obj if isinstance(obj, list) else [obj]
        for it in items:
            if not isinstance(it, dict):
                continue
            # possible author fields
            author = it.get("author") or it.get("creator") or it.get("contributor")
            if author:
                auths = author if isinstance(author, list) else [author]
                for a in auths:
                    if isinstance(a, dict):
                        name = a.get("name") or a.get("givenName") or a.get("familyName") or ""
                    else:
                        name = str(a)
                    if AI_PATTERN.search(name):
                        return True, f"jsonld_author:{name}"
            # sometimes byline is in 'description' or other free fields
            for key in ("description","headline","name"):
                v = it.get(key)
                if isinstance(v, str) and AI_PATTERN.search(v):
                    return True, f"jsonld_field:{key}"
    return False, None

def extract_meta_byline(soup):
    # common meta fields
    metas = []
    for m in soup.find_all("meta"):
        name = (m.get("name") or m.get("property") or "").lower()
        content = m.get("content") or ""
        if name and content:
            metas.append((name, content))
    # check meta author
    for name, content in metas:
        if "author" in name:
            if AI_PATTERN.search(content):
                return True, f"meta_author:{content}"
    # also check other meta tags for AI phrase
    for name, content in metas:
        if AI_PATTERN.search(content):
            return True, f"meta_{name}:{content[:60]}"
    return False, None

def extract_visible_byline(soup):
    # class/id heuristics for byline containers
    candidates = []
    for cls in ["byline", "c-byline__author", "author", "article__byline", "byline-author", "article-author", "credit"]:
        found = soup.find_all(attrs={"class": re.compile(cls, re.I)})
        for f in found:
            txt = f.get_text(" ", strip=True)
            if txt:
                candidates.append(("class", cls, txt))
    for idv in ["byline", "author", "credit"]:
        found = soup.find_all(attrs={"id": re.compile(idv, re.I)})
        for f in found:
            txt = f.get_text(" ", strip=True)
            if txt:
                candidates.append(("id", idv, txt))
    # paragraphs near top heuristic
    top_text = soup.get_text(" ", strip=True)[:1200]
    m = re.search(r"(Reporter.*?AI|By\s+[A-Z][\w\s\.,'-]{2,120})", top_text, re.I)
    if m:
        candidates.append(("heuristic", "top", m.group(0).strip()))
    # now check candidates for AI phrase
    for kind, tag, txt in candidates:
        if AI_PATTERN.search(txt):
            return True, f"visible_{kind}:{tag}:{txt}"
    # also return the best candidate for logging / byline extraction if none matched
    if candidates:
        return False, f"visible_best:{candidates[0][2][:120]}"
    return False, None

def find_ai_in_body_or_anywhere(soup):
    # check article body first
    article = soup.find("article")
    if article:
        text = " ".join(p.get_text(" ", strip=True) for p in article.find_all("p"))
        if AI_PATTERN.search(text):
            return True, "body:article"
    # common container classes
    for cls in ["article-body", "entry-content", "story-body", "article__body", "article-content", "ndc-article-body"]:
        node = soup.find(attrs={"class": re.compile(cls, re.I)})
        if node:
            text = " ".join(p.get_text(" ", strip=True) for p in node.find_all("p"))
            if AI_PATTERN.search(text):
                return True, f"body_class:{cls}"
    # whole document fallback
    full = soup.get_text(" ", strip=True)
    if AI_PATTERN.search(full):
        return True, "body:fulltext"
    return False, None

def extract_title(soup):
    if soup.find("h1"):
        t = soup.find("h1").get_text(" ", strip=True)
        if t:
            return t
    # check og / jsonld
    og = soup.find("meta", property="og:title")
    if og and og.get("content"):
        return og.get("content").strip()
    # check JSON-LD headline
    jsonlds = extract_jsonld_candidates(soup)
    for obj in jsonlds:
        items = obj if isinstance(obj, list) else [obj]
        for it in items:
            if isinstance(it, dict):
                for key in ("headline","name","title"):
                    if it.get(key):
                        return it.get(key)
    if soup.title and soup.title.string:
        return soup.title.string.strip()
    return ""

def extract_date(soup):
    # try JSON-LD first
    jsonlds = extract_jsonld_candidates(soup)
    for obj in jsonlds:
        items = obj if isinstance(obj, list) else [obj]
        for it in items:
            if isinstance(it, dict):
                for key in ("datePublished","dateCreated","dateModified","datepublished"):
                    v = it.get(key)
                    if v:
                        iso = parse_date_try(v)
                        if iso:
                            return iso, v, "jsonld"
    # try meta tags
    for tagname, attrs in [("meta", {"property":"article:published_time"}), ("meta", {"name":"date"}), ("meta", {"name":"pubdate"})]:
        t = soup.find(tagname, attrs=attrs)
        if t:
            v = t.get("content") or t.get("value") or (t.string if t.string else "")
            if v:
                iso = parse_date_try(v)
                if iso:
                    return iso, v, "meta"
    # time tag
    t = soup.find("time")
    if t:
        v = t.get("datetime") or t.get_text(" ", strip=True)
        if v:
            iso = parse_date_try(v)
            if iso:
                return iso, v, "time"
    # fallback: try to find "Published" lines in top text
    top = soup.get_text(" ", strip=True)[:2000]
    m = re.search(r"(Published|Posted|Updated)[:\s]+\b(.{6,80}?)\b(?=By\s|$)", top, re.I)
    if m:
        v = m.group(2).strip()
        iso = parse_date_try(v)
        return iso or None, v, "heuristic"
    return None, "", None

def extract_body(soup):
    # prefer article tag
    article = soup.find("article")
    if article:
        ps = [p.get_text(" ", strip=True) for p in article.find_all("p")]
        body = " ".join([p for p in ps if p])
        if len(body) >= MIN_BODY_LEN:
            return body
    # try container classes
    for cls in ["article-body", "article_body", "entry-content", "story-body", "article__body", "gnt_ar_b", "article-content", "ndc-article-body"]:
        node = soup.find(attrs={"class": re.compile(cls, re.I)})
        if node:
            ps = [p.get_text(" ", strip=True) for p in node.find_all("p")]
            body = " ".join([p for p in ps if p])
            if len(body) >= MIN_BODY_LEN:
                return body
    # fallback: join all p tags
    p_tags = soup.find_all("p")
    body = " ".join([p.get_text(" ", strip=True) for p in p_tags])
    return body

def extract_byline(soup, jsonlds=None):
    """
    Try to extract a byline/author name for CSV:
    - JSON-LD author(s)
    - meta author tags
    - visible byline elements
    - fallback: empty string
    Returns a short string (first meaningful author/byline encountered).
    """
    # JSON-LD
    if jsonlds is None:
        jsonlds = extract_jsonld_candidates(soup)
    for obj in jsonlds:
        items = obj if isinstance(obj, list) else [obj]
        for it in items:
            if not isinstance(it, dict):
                continue
            author = it.get("author") or it.get("creator") or it.get("contributor")
            if author:
                auths = author if isinstance(author, list) else [author]
                names = []
                for a in auths:
                    if isinstance(a, dict):
                        name = a.get("name") or a.get("givenName") or a.get("familyName")
                    else:
                        name = str(a)
                    if name:
                        names.append(name.strip())
                if names:
                    return "; ".join(names)
            # also check 'publisher'->'name' sometimes used
            pub = it.get("publisher")
            if isinstance(pub, dict) and pub.get("name"):
                # not an author, but may be useful; return empty author in that case
                pass

    # meta author
    for m in soup.find_all("meta"):
        name = (m.get("name") or m.get("property") or "").lower()
        content = m.get("content") or ""
        if "author" in name and content:
            return content.strip()

    # visible byline heuristics
    for cls in ["byline", "c-byline__author", "author", "article__byline", "byline-author", "article-author", "credit"]:
        found = soup.find_all(attrs={"class": re.compile(cls, re.I)})
        for f in found:
            txt = f.get_text(" ", strip=True)
            if txt:
                # sanitize a bit (remove extra whitespace)
                txt = re.sub(r'\s+', ' ', txt).strip()
                return txt

    for idv in ["byline", "author", "credit"]:
        found = soup.find_all(attrs={"id": re.compile(idv, re.I)})
        for f in found:
            txt = f.get_text(" ", strip=True)
            if txt:
                txt = re.sub(r'\s+', ' ', txt).strip()
                return txt

    # fallback: try small heuristic in top text like "By Jane Doe"
    top_text = soup.get_text(" ", strip=True)[:1200]
    m = re.search(r"\bBy\s+([A-Z][\w\-\.\s',]{2,80})", top_text)
    if m:
        return m.group(1).strip()

    return ""

def infer_publication_from_url(url):
    if not url:
        return "Local Paper"
    try:
        p = urlparse(url)
        domain = p.netloc.lower()
    except Exception:
        domain = url.lower()
    # try exact match first, then endswith checks
    if domain in PUB_DOMAIN_MAP:
        return PUB_DOMAIN_MAP[domain]
    for key, val in PUB_DOMAIN_MAP.items():
        if domain.endswith(key):
            return val
    # final fallback: use domain itself prettified
    if domain:
        return domain.replace("www.", "")
    return "Local Paper"

def find_canonical_url(soup, jsonlds=None):
    # link rel=canonical
    linkrel = soup.find("link", {"rel":"canonical"})
    if linkrel and linkrel.get("href"):
        return linkrel.get("href").strip()
    # JSON-LD url field
    if jsonlds is None:
        jsonlds = extract_jsonld_candidates(soup)
    for obj in jsonlds:
        items = obj if isinstance(obj, list) else [obj]
        for it in items:
            if isinstance(it, dict) and it.get("url"):
                return it.get("url")
    return ""

# ----- file processing -----
def process_file(path: Path, out_dir: Path):
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except Exception as e:
        print(f"READ ERROR {path}: {e}")
        return None, f"read_error:{e}"

    soup = BeautifulSoup(text, "html.parser")

    title = extract_title(soup) or path.stem
    jsonlds = extract_jsonld_candidates(soup)
    date_iso, date_raw, date_src = extract_date(soup)
    body = extract_body(soup) or ""
    body_len = len(body)

    # AI detection
    jd_match, jd_info = find_ai_in_jsonld(jsonlds)
    if jd_match:
        match_reason = jd_info
    else:
        m_match, m_info = extract_meta_byline(soup)
        if m_match:
            match_reason = m_info
        else:
            v_match, v_info = extract_visible_byline(soup)
            if v_match:
                match_reason = v_info
            else:
                b_match, b_info = find_ai_in_body_or_anywhere(soup)
                if b_match:
                    match_reason = b_info
                else:
                    match_reason = None

    if not match_reason:
        # skipped - not AI
        return None, f"no_ai_phrase; body_len={body_len}"

    if body_len < MIN_BODY_LEN:
        return None, f"short_body_len={body_len}"

    # byline extraction
    byline = extract_byline(soup, jsonlds=jsonlds) or ""

    # determine canonical/source URL
    canonical = find_canonical_url(soup, jsonlds=jsonlds) or ""
    if not canonical:
        # try to find obvious absolute links in page (first article link)
        a = soup.find("a", href=True)
        if a and a.get("href", "").startswith("http"):
            canonical = a.get("href")
    if not canonical:
        # fallback to source file path
        canonical = str(path)

    # infer publication
    publication = infer_publication_from_url(canonical)

    # filename and saving
    safe = safe_filename(title)
    datepart = date_iso or re.sub(r'\s+','_', date_raw)[:30] if date_raw else ""
    fname = safe + (("_" + datepart) if datepart else "") + ".txt"
    out_folder = out_dir / "AI-Assisted"
    out_folder.mkdir(parents=True, exist_ok=True)
    out_path = out_folder / fname

    # avoid collisions
    counter = 1
    while out_path.exists():
        out_path = out_folder / (f"{safe}_{counter}{'_' + datepart if datepart else ''}.txt")
        counter += 1

    try:
        with out_path.open("w", encoding="utf-8") as f:
            f.write(f"Title: {title}\n")
            f.write(f"Byline: {byline}\n")
            f.write(f"BylineMatch: {match_reason}\n")
            f.write(f"Date (ISO): {date_iso or ''}\n")
            f.write(f"Date (raw): {date_raw or ''}\n")
            if canonical:
                f.write(f"Source URL: {canonical}\n")
            f.write("\n")
            f.write(body)
    except Exception as e:
        return None, f"write_error:{e}"

    # Build CSV row (fields: filename,publication,url,iso_date,raw_date,byline,folder)
    row = {
        "filename": str(out_path.relative_to(out_dir)),
        "publication": publication,
        "url": canonical,
        "iso_date": date_iso or "",
        "raw_date": date_raw or "",
        "byline": byline,
        "folder": CSV_FOLDER_LABEL,
    }
    print(f"SAVED: {out_path}  (matched={match_reason})")
    return row, match_reason

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--in", "-i", dest="in_dir", default="AI_assisted_HTML", help="Folder with saved HTML files")
    parser.add_argument("--out", "-o", dest="out_dir", default="/Users/sofiagiannuzzi/Desktop/text_analysis_code/output", help="Output folder")
    parser.add_argument("--overwrite-index", action="store_true", help="Overwrite the CSV index (default appends after sorting); when set, existing CSV will be replaced")
    args = parser.parse_args()

    in_dir = Path(args.in_dir)
    if not in_dir.exists():
        print("Input folder does not exist:", in_dir)
        return

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_csv_path = out_dir / "ai_articles_index.csv"

    rows = []
    processed = 0
    skipped = 0
    details = []

    # iterate recursively and process .html/.htm files
    for path in sorted(in_dir.rglob("*")):
        if path.is_file() and path.suffix.lower() in (".html", ".htm"):
            row, reason = process_file(path, out_dir)
            if row:
                rows.append(row)
                processed += 1
            else:
                skipped += 1
                details.append((str(path), reason))

    # sort rows by iso_date (ISO strings sort lexicographically correctly); put empty iso_date at end
    def sort_key(r):
        iso = r.get("iso_date") or ""
        return (0, iso) if iso else (1, "")

    rows_sorted = sorted(rows, key=sort_key)

    # If overwrite flag set, replace existing CSV; otherwise if CSV exists, read existing rows and append & resort
    if out_csv_path.exists() and not args.overwrite_index:
        # read existing CSV rows and combine
        try:
            with out_csv_path.open("r", encoding="utf-8", newline="") as f:
                reader = csv.DictReader(f)
                existing = list(reader)
        except Exception as e:
            print("Failed to read existing CSV, will overwrite instead:", e)
            existing = []
        # normalize columns of existing rows (ensure same keys)
        for er in existing:
            # ensure keys present
            for k in ["filename","publication","url","iso_date","raw_date","byline","folder"]:
                if k not in er:
                    er[k] = er.get(k, "")
        combined = existing + rows_sorted
        # remove duplicates by filename+url (keep later entries)
        seen = {}
        deduped = []
        for r in combined:
            key = (r.get("filename",""), r.get("url",""))
            seen[key] = r
        # preserve insertion order of seen values by iterating seen.values()
        deduped = list(seen.values())
        # resort deduped
        rows_sorted = sorted(deduped, key=sort_key)

    # write final CSV (overwrite)
    fieldnames = ["filename","publication","url","iso_date","raw_date","byline","folder"]
    try:
        with out_csv_path.open("w", encoding="utf-8", newline="") as csvf:
            writer = csv.DictWriter(csvf, fieldnames=fieldnames)
            writer.writeheader()
            for r in rows_sorted:
                # ensure all fields exist
                rowout = {k: (r.get(k) or "") for k in fieldnames}
                writer.writerow(rowout)
    except Exception as e:
        print("Failed to write CSV:", e)
        return

    print(f"Done. Saved: {processed}. Skipped: {skipped}. Index: {out_csv_path}")
    print("\nSample skipped files (up to 20):")
    for p, r in details[:20]:
        print(f" - {p}: {r}")

if __name__ == "__main__":
    main()
 