import os
import csv
import re
from pathlib import Path

# === CONFIG ===
AI_DIR = "/Users/sofiagiannuzzi/Desktop/text_analysis_code/output/AI-Assisted"
REG_DIR = "/Users/sofiagiannuzzi/Desktop/text_analysis_code/output/regular_articles"
OUTPUT_CSV = "/Users/sofiagiannuzzi/Desktop/text_analysis_code/analysis/perdoc_tokens.csv"

# Simple tokenizer: keeps words, numbers, and punctuation separately
TOKEN_PATTERN = re.compile(r"\w+|[^\w\s]", re.UNICODE)

def tokenize(text: str):
    """Simple whitespace + punctuation tokenizer."""
    tokens = TOKEN_PATTERN.findall(text.lower())
    return [t for t in tokens if t.strip()]

def process_folder(folder_path: str, corpus_label: str):
    """Yield one dict per text file."""
    folder = Path(folder_path)
    if not folder.exists():
        print(f"⚠️  Folder not found: {folder}")
        return
    for file in sorted(folder.glob("*.txt")):
        try:
            with open(file, "r", encoding="utf-8") as f:
                text = f.read()
            toks = tokenize(text)
            yield {
                "filename": file.name,
                "corpus": corpus_label,
                "tokens": " ".join(toks),
            }
        except Exception as e:
            print(f"❌ Error reading {file}: {e}")

def main():
    print("🔍 Generating perdoc_tokens.csv …")
    rows = []
    rows.extend(process_folder(AI_DIR, "AI"))
    rows.extend(process_folder(REG_DIR, "Regular"))

    if not rows:
        print("⚠️ No text files found in corpus folders.")
        return

    os.makedirs(os.path.dirname(OUTPUT_CSV), exist_ok=True)
    with open(OUTPUT_CSV, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["filename", "corpus", "tokens"])
        writer.writeheader()
        writer.writerows(rows)

    print(f"✅ Wrote {len(rows)} rows to {OUTPUT_CSV}")

if __name__ == "__main__":
    main()
