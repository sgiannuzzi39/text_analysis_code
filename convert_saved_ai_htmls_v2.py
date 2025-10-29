#!/usr/bin/env python3
"""
convert_saved_ai_htmls_v2.py

Improved processor for manually-saved HTMLs (downloaded by browser).
Saves files whose byline (or nearby metadata/body) indicates AI assistance.

Usage:
  python3 convert_saved_ai_htmls_v2.py --in AI_assisted_HTML --out output

Dependencies:
  pip install beautifulsoup4 python-dateutil
"""
from pathlib import Path
import re, os, csv, json, argparse
from bs4 import BeautifulSoup
from dateutil import parser as dtparser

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
DATE_ATTEMPTS = 3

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
        # return ISO format
        if dt.tzinfo is None:
            return dt.isoformat()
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
            # try to find embedded JSON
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
        # obj may be dict or list
        items = obj if isinstance(obj, list) else [obj]
        for it in items:
            if not isinstance(it, dict):
                continue
            # possible author fields
            author = it.get("author") or it.get("creator") or it.get("contributor")
            if author:
                # author can be list/dict/str
                if isinstance(author, list):
                    auths = author
                else:
                    auths = [author]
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
    # also check other meta tags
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
    # paragraphs near top
    top_text = soup.get_text(" ", strip=True)[:1200]
    m = re.search(r"(Reporter.*?AI|By\s+[A-Z][\w\s\.,'-]{2,120})", top_text, re.I)
    if m:
        candidates.append(("heuristic", "top", m.group(0).strip()))
    # now check candidates for AI phrase
    for kind, tag, txt in candidates:
        if AI_PATTERN.search(txt):
            return True, f"visible_{kind}:{tag}:{txt}"
    # also return the best candidate for logging if none matched
    if candidates:
        return False, f"visible_best:{candidates[0][2][:120]}"
    return False, None

def find_ai_in_body_or_anywhere(soup):
    # check article body first
    # article tag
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

# ----- file processing ----- 

def process_file(path: Path, out_dir: Path, csv_writer):
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except Exception as e:
        print(f"READ ERROR {path}: {e}")
        return False, "read_error"

    soup = BeautifulSoup(text, "html.parser")

    title = extract_title(soup) or path.stem
    date_iso, date_raw, date_src = extract_date(soup)
    body = extract_body(soup) or ""
    body_len = len(body)

    # 1) JSON-LD author check
    jsonlds = extract_jsonld_candidates(soup)
    jd_match, jd_info = find_ai_in_jsonld(jsonlds)
    if jd_match:
        match_reason = jd_info
    else:
        # 2) meta fields
        m_match, m_info = extract_meta_byline(soup)
        if m_match:
            match_reason = m_info
        else:
            # 3) visible byline elements
            v_match, v_info = extract_visible_byline(soup)
            if v_match:
                match_reason = v_info
            else:
                # 4) body or anywhere
                b_match, b_info = find_ai_in_body_or_anywhere(soup)
                if b_match:
                    match_reason = b_info
                else:
                    match_reason = None

    if not match_reason:
        # log short reason why skipped
        reason = f"no_ai_phrase; body_len={body_len}"
        return False, reason

    # filter out pages with very short body
    if body_len < MIN_BODY_LEN:
        return False, f"short_body_len={body_len}"

    # passed — save to AI-Assisted folder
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
            f.write(f"BylineMatch: {match_reason}\n")
            f.write(f"Date (ISO): {date_iso or ''}\n")
            f.write(f"Date (raw): {date_raw or ''}\n")
            # try to get canonical URL if present
            canonical = ""
            linkrel = soup.find("link", {"rel":"canonical"})
            if linkrel and linkrel.get("href"):
                canonical = linkrel.get("href")
            elif jsonlds:
                # try jsonld url field
                for obj in jsonlds:
                    items = obj if isinstance(obj, list) else [obj]
                    for it in items:
                        if isinstance(it, dict) and it.get("url"):
                            canonical = it.get("url")
                            break
                    if canonical:
                        break
            if canonical:
                f.write(f"Source URL: {canonical}\n")
            f.write("\n")
            f.write(body)
    except Exception as e:
        return False, f"write_error:{e}"

    # write CSV row
    csv_writer.writerow({
        "filename": str(out_path.relative_to(out_dir)),
        "source_file": str(path),
        "title": title,
        "byline_match": match_reason,
        "date_iso": date_iso or "",
        "date_raw": date_raw or "",
    })
    print(f"SAVED: {out_path}  (matched={match_reason})")
    return True, match_reason

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--in", "-i", dest="in_dir", default="AI_assisted_HTML", help="Folder with saved HTML files")
    parser.add_argument("--out", "-o", dest="out_dir", default="output", help="Output folder")
    args = parser.parse_args()

    in_dir = Path(args.in_dir)
    if not in_dir.exists():
        print("Input folder does not exist:", in_dir)
        return

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "ai_articles_index.csv"
    newfile = not csv_path.exists()

    with csv_path.open("a", newline="", encoding="utf-8") as csvf:
        fieldnames = ["filename","source_file","title","byline_match","date_iso","date_raw"]
        writer = csv.DictWriter(csvf, fieldnames=fieldnames)
        if newfile:
            writer.writeheader()

        processed = 0
        skipped = 0
        details = []
        # iterate recursively
        for path in sorted(in_dir.rglob("*")):
            if path.is_file() and path.suffix.lower() in (".html", ".htm"):
                ok, reason = process_file(path, out_dir, writer)
                if ok:
                    processed += 1
                else:
                    skipped += 1
                    details.append((str(path), reason))
        print(f"Done. Saved: {processed}. Skipped: {skipped}. Index: {csv_path}")
        # print a short sample of skipped reasons to help debugging
        print("\nSample skipped files (up to 20):")
        for p, r in details[:20]:
            print(f" - {p}: {r}")

if __name__ == "__main__":
    main()
