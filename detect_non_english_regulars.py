#!/usr/bin/env python3
"""
detect_non_english_regulars.py

Scans the regular_articles_index_cleaned.csv file and prints any text files that
are not primarily English, using simple language detection.
"""

import csv
import os
from pathlib import Path

try:
    from langdetect import detect
except ImportError:
    print("⚠️  Please install langdetect first: pip install langdetect")
    exit(1)

# === CONFIG ===
CSV_PATH = Path("/Users/sofiagiannuzzi/Desktop/text_analysis_code/output/regular_articles_index_cleaned.csv")
BASE_DIR = Path("/Users/sofiagiannuzzi/Desktop/text_analysis_code/output/regular_articles")

# columns that might contain paths
CANDIDATE_COLS = ["filepath", "path", "file", "file_path", "filename", "relative_path"]

def detect_language_of_file(file_path: Path) -> str:
    """Return ISO language code or 'unknown'."""
    try:
        text = file_path.read_text(encoding="utf-8", errors="ignore")
        if len(text.strip()) < 40:  # too short to judge
            return "too_short"
        lang = detect(text)
        return lang
    except Exception as e:
        return f"error: {e}"

def main():
    if not CSV_PATH.exists():
        print(f"❌ Metadata CSV not found: {CSV_PATH}")
        return

    with open(CSV_PATH, newline='', encoding="utf-8", errors="ignore") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    # choose which column holds the filename/path
    col = None
    for c in CANDIDATE_COLS:
        if c in reader.fieldnames:
            col = c
            break
    if not col:
        print(f"❌ No path/filename column found in {CSV_PATH}")
        print(f"Columns: {reader.fieldnames}")
        return

    print(f"🔍 Checking {len(rows)} records for non-English language...")
    non_english = []
    for r in rows:
        raw_path = str(r.get(col, "")).strip()
        if not raw_path:
            continue
        candidate = Path(raw_path)
        if not candidate.is_absolute():
            candidate = BASE_DIR / raw_path
        if not candidate.exists():
            # try searching recursively
            matches = list(BASE_DIR.rglob(candidate.name))
            if matches:
                candidate = matches[0]
            else:
                continue

        lang = detect_language_of_file(candidate)
        if lang not in ("en", "too_short"):
            non_english.append((candidate, lang))

    if not non_english:
        print("✅ All files appear to be English (or too short to detect).")
        return

    print("\n⚠️  Possible non-English files detected:\n")
    for path, lang in non_english:
        print(f" - {path.name} → {lang}")

    print(f"\nTotal non-English: {len(non_english)}")

if __name__ == "__main__":
    main()
