#!/usr/bin/env python3
"""
make_perdoc_tokens.py

Scan two folders (AI and Regular), tokenize each .txt file, and write:
 - perdoc_tokens.csv         (combined)
 - ai_perdoc_tokens.csv      (AI only)
 - reg_perdoc_tokens.csv     (Regular only)

Output CSV columns:
 filename, corpus, tokens, token_count, type_count

Adjust AI_DIR, REG_DIR, OUTPUT_DIR as needed.
"""
from pathlib import Path
import csv
import re
import sys

# === CONFIG ===
AI_DIR = Path("/Users/sofiagiannuzzi/Desktop/text_analysis_code/output/AI-Assisted")
REG_DIR = Path("/Users/sofiagiannuzzi/Desktop/text_analysis_code/output/regular_articles")
OUTPUT_DIR = Path("/Users/sofiagiannuzzi/Desktop/text_analysis_code/analysis")

COMBINED_CSV = OUTPUT_DIR / "perdoc_tokens.csv"
AI_CSV = OUTPUT_DIR / "ai_perdoc_tokens.csv"
REG_CSV = OUTPUT_DIR / "reg_perdoc_tokens.csv"

# Tokenization: keep words and common contractions, numbers; keep punctuation tokens separated
TOKEN_PATTERN = re.compile(r"\b[\w']+\b|[^\s\w]", flags=re.UNICODE)

# File extensions to include (case-insensitive)
EXTENSIONS = {".txt"}

def tokenize(text: str):
    """Return list of tokens (lowercased)."""
    toks = TOKEN_PATTERN.findall(text)
    return [t.lower() for t in toks if t.strip()]

def read_text_file(path: Path) -> str:
    """Read text file with a safe fallback for encodings."""
    try:
        return path.read_text(encoding="utf-8")
    except Exception:
        # fallback: read bytes and decode with replacement
        try:
            b = path.read_bytes()
            return b.decode("utf-8", errors="replace")
        except Exception:
            # Last resort: return empty string
            return ""

def gather_txt_files(folder: Path):
    """Return sorted list of .txt files under folder (recursive)."""
    if not folder.exists():
        return []
    # include files recursively, but skip hidden files/dirs
    files = [p for p in sorted(folder.rglob("*")) if p.is_file() and p.suffix.lower() in EXTENSIONS and not any(part.startswith('.') for part in p.parts)]
    return files

def process_files(file_paths, corpus_label):
    """Process a list of Path objects and return list of dict rows."""
    rows = []
    for p in file_paths:
        try:
            text = read_text_file(p)
            toks = tokenize(text)
            token_count = len(toks)
            type_count = len(set(toks))
            # join tokens with single space (matches what the browser script expects)
            tokens_joined = " ".join(toks)
            # Use filename (basename) by default; change to relative path if you prefer
            rows.append({
                "filename": p.name,
                "corpus": corpus_label,
                "tokens": tokens_joined,
                "token_count": token_count,
                "type_count": type_count
            })
        except Exception as e:
            print(f"ERROR processing {p}: {e}", file=sys.stderr)
    return rows

def write_csv(path: Path, rows, fieldnames):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for r in rows:
            # Ensure all expected fields exist
            out = {k: r.get(k, "") for k in fieldnames}
            writer.writerow(out)

def main():
    print("Scanning folders:")
    print(f" - AI:      {AI_DIR}")
    print(f" - Regular: {REG_DIR}")
    ai_files = gather_txt_files(AI_DIR)
    reg_files = gather_txt_files(REG_DIR)
    print(f"Found {len(ai_files)} AI files, {len(reg_files)} Regular files.")

    ai_rows = process_files(ai_files, "AI")
    reg_rows = process_files(reg_files, "Regular")

    combined = ai_rows + reg_rows

    fieldnames = ["filename", "corpus", "tokens", "token_count", "type_count"]

    # write all three CSVs
    write_csv(COMBINED_CSV, combined, fieldnames)
    write_csv(AI_CSV, ai_rows, fieldnames)
    write_csv(REG_CSV, reg_rows, fieldnames)

    print(f"\nWROTE:")
    print(f" - Combined: {COMBINED_CSV}  (rows: {len(combined)})")
    print(f" - AI only:  {AI_CSV}        (rows: {len(ai_rows)})")
    print(f" - Reg only: {REG_CSV}        (rows: {len(reg_rows)})")
    print("\nIf Regular CSV has 0 rows, check that the Regular folder path is correct and that .txt files exist (non-hidden).")

if __name__ == "__main__":
    main()
