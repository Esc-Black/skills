#!/usr/bin/env python3
"""Check local page anchors. A match is not a semantic verification."""
import argparse
import json
import re
import shutil
import subprocess
import sys
import unicodedata
from functools import lru_cache
from pathlib import Path


def normalize(value):
    s = unicodedata.normalize("NFKC", value).casefold().replace("\u00ad", "")
    s = re.sub(r"(?<=[a-z])-\s*\n\s*(?=[a-z])", "", s)
    # PDF extraction often separates the sign from the number it belongs to.
    s = re.sub(r"−\s*(?=\d)", "-", s)
    s = re.sub(r"(?<!\w)([+-])\s+(?=\d)", r"\1", s)
    return re.sub(r"\s+", " ", s).strip().replace("−", "-")


def matches(text, anchor):
    # Avoid finding 3 in 13, 3.1 in 13.10, or a positive value in -3.1.
    a = normalize(anchor)
    if not a:
        raise ValueError("empty anchor")
    # Keep grouped thousands and scientific notation intact as well.
    start = r"(?<![\d.+-])(?<!\d,)(?<!\de)" if re.match(r"[+-]?\d", a) else ""
    end = r"(?!\d|[.,]\d|e[+-]?\d)" if a[-1].isdigit() else ""
    return re.search(start + re.escape(a) + end, text) is not None


@lru_cache(maxsize=24)
def document(path):
    if not path.is_file():
        raise ValueError(f"missing local file {path}")
    if path.suffix.lower() == ".txt":
        return path.read_text(encoding="utf-8").split("\f")
    if path.suffix.lower() != ".pdf":
        raise ValueError("expected .pdf or .txt")
    try:
        from pypdf import PdfReader
    except ImportError:
        if not shutil.which("pdftotext"):
            raise ValueError("install pypdf or pdftotext to read PDFs")
        data = subprocess.check_output(["pdftotext", "-layout", str(path), "-"])
        return data.decode("utf-8").removesuffix("\f").split("\f")
    return PdfReader(str(path)).pages


@lru_cache(maxsize=256)
def read_page(path, page):
    pages = document(path)
    if type(page) is not int or not 1 <= page <= len(pages):
        raise ValueError(f"invalid PDF page {page} for {len(pages)} pages")
    item = pages[page - 1]
    return normalize(item if isinstance(item, str) else item.extract_text())


def check(file):
    entries = json.loads(file.read_text(encoding="utf-8"))
    if not isinstance(entries, list) or not entries:
        raise ValueError("expected nonempty JSON array")
    ids, failed = set(), 0
    for i, e in enumerate(entries, 1):
        try:
            key = e["id"]
            if not isinstance(key, str) or not key.strip() or key in ids:
                raise ValueError("empty or duplicate id")
            ids.add(key)
            parts = e["anchors"]
            if not isinstance(parts, list) or not parts or not all(isinstance(a, str) for a in parts):
                raise ValueError("expected list of anchor strings")
            path = (file.parent / e["file"]).resolve()
            text = read_page(path, e["page"])
            missing = [a for a in parts if not matches(text, a)]
            if missing:
                raise ValueError(f"{key} missing {missing}")
            print(f'OK {key} {path.name} p.{e["page"]}')
        except Exception as error:
            failed += 1
            print(f"CHECK entry {i}: {error}", file=sys.stderr)
    print(f"{len(entries)-failed}/{len(entries)} page checks passed. Verify meaning and table alignment manually.")
    return int(failed > 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    try:
        status = check(parser.parse_args().ledger)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    sys.exit(status)
