#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Merge OCR texts (photo pages) and ASR texts (lecture audio) into one list of entries.

Output: entries.jsonl (one JSON object per line) + entries.json

Entry ids:
    P001..  photos, ordered by filename (IMG<timestamp> sorts chronologically)
    A001..  audio chunks, ~380 characters each, split on sentence boundaries
"""
import argparse
import json
import os
import re
import sys


def split_sentences(text):
    """Split Chinese text into sentence-ish pieces, keeping punctuation."""
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    parts = re.split(r"(?<=[。！？；!?;\n])", text)
    return [p.strip() for p in parts if p.strip()]


def chunk_text(text, max_chars=380):
    sents = split_sentences(text)
    chunks = []
    cur = ""
    for s in sents:
        if cur and len(cur) + len(s) > max_chars:
            chunks.append(cur.strip())
            cur = s
        else:
            cur += s
    if cur.strip():
        chunks.append(cur.strip())
    return chunks


def collect_photos(ocr_dir):
    items = []
    if not os.path.isdir(ocr_dir):
        return items
    for name in os.listdir(ocr_dir):
        if not name.lower().endswith(".md"):
            continue
        stem = os.path.splitext(name)[0]
        path = os.path.join(ocr_dir, name)
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read().strip()
        items.append((stem, text))
    items.sort(key=lambda x: x[0])
    return items


def collect_audio(asr_dir):
    items = []
    if not os.path.isdir(asr_dir):
        return items
    for name in os.listdir(asr_dir):
        if not name.lower().endswith(".txt"):
            continue
        stem = os.path.splitext(name)[0]
        path = os.path.join(asr_dir, name)
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read().strip()
        items.append((stem, text))
    items.sort(key=lambda x: x[0])
    return items


def main():
    ap = argparse.ArgumentParser(description="Merge OCR + ASR into entries")
    ap.add_argument("--ocr", default=os.path.join("out", "ocr"))
    ap.add_argument("--asr", default=os.path.join("out", "asr"))
    ap.add_argument("--out", default=os.path.join("out", "merge"))
    ap.add_argument("--chunk-chars", type=int, default=380)
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    entries = []
    p_idx = 0
    for stem, text in collect_photos(args.ocr):
        p_idx += 1
        entries.append({
            "id": f"P{p_idx:03d}",
            "type": "photo",
            "source": stem,
            "chars": len(text),
            "text": text,
        })
    a_idx = 0
    for stem, text in collect_audio(args.asr):
        chunks = chunk_text(text, args.chunk_chars)
        for k, ch in enumerate(chunks, 1):
            a_idx += 1
            entries.append({
                "id": f"A{a_idx:03d}",
                "type": "audio",
                "source": f"{stem}#{k}",
                "chars": len(ch),
                "text": ch,
            })

    jsonl_path = os.path.join(args.out, "entries.jsonl")
    with open(jsonl_path, "w", encoding="utf-8") as f:
        for e in entries:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    with open(os.path.join(args.out, "entries.json"), "w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False, indent=2)

    photos = [e for e in entries if e["type"] == "photo"]
    audios = [e for e in entries if e["type"] == "audio"]
    print(f"photos={len(photos)} audio_chunks={len(audios)} total={len(entries)} "
          f"chars={sum(e['chars'] for e in entries)}")


if __name__ == "__main__":
    main()
