#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Verify a review outline against entries, ranking and ASR transcripts.

Checks:
  1. ids referenced in the outline exist in entries (P001.. / A001..);
  2. every "核心" cluster of the ranking is referenced by the outline;
  3. each `老师原话：“...”` quote can be found (fuzzily) in the ASR text.

Usage:
    python verify_outline.py 复习提纲.md --entries out/merge/entries.jsonl \
        --ranking out/rank_final/ranking.json --asr out/asr --report out/verify-report.md
"""
import argparse
import difflib
import json
import os
import re
import sys

PUNCT_RE = re.compile(r"[\s，。、；：！？,.;:!?“”‘’\"'（）()《》【】\[\]「」『』—–\-…·]")
ID_RE = re.compile(r"\b([PA])(\d{1,3})\b")
RANGE_RE = re.compile(r"\b([PA])(\d{1,3})\s*[–—\-~～至到]\s*[PA]?(\d{1,3})\b")
QUOTE_RE = re.compile(r"“([^”]+)”|\"([^\"]+)\"|「([^」]+)」|『([^』]+)』")


def norm(t):
    return PUNCT_RE.sub("", t or "")


def load_jsonl(path):
    out = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def load_asr(asr_dir):
    texts = []
    if not asr_dir or not os.path.isdir(asr_dir):
        return texts
    for n in sorted(os.listdir(asr_dir)):
        if n.lower().endswith(".txt"):
            with open(os.path.join(asr_dir, n), "r", encoding="utf-8", errors="replace") as f:
                texts.append(f.read())
    return texts


def extract_ids(md):
    ids = set()
    # ranges first (e.g. P59–62)
    for m in RANGE_RE.finditer(md):
        pre, a, b = m.group(1), int(m.group(2)), int(m.group(3))
        for n in range(min(a, b), max(a, b) + 1):
            ids.add(f"{pre}{n:03d}")
    for m in ID_RE.finditer(md):
        ids.add(f"{m.group(1)}{int(m.group(2)):03d}")
    return ids


def find_quotes(md):
    out = []
    for i, line in enumerate(md.splitlines(), 1):
        if "原话" in line:
            for groups in QUOTE_RE.findall(line):
                if isinstance(groups, tuple):
                    q = next((g for g in groups if g), "")
                else:
                    q = groups
                q = q.strip()
                if len(q) >= 2:
                    out.append((i, q))
    return out


def best_ratio(q, asr_texts):
    nq = norm(q)
    if not nq:
        return 0.0
    best = 0.0
    for t in asr_texts:
        nt = norm(t)
        if nq in nt:
            return 1.0
        # window search: compare against substrings of similar length
        sm = difflib.SequenceMatcher(None, nq, nt, autojunk=False)
        m = sm.find_longest_match(0, len(nq), 0, len(nt))
        if m.size >= 2:
            seg = nt[m.b:m.b + m.size]
            r = difflib.SequenceMatcher(None, nq, seg, autojunk=False).ratio()
            best = max(best, r)
        # also compare whole chunk quickly for short quotes
        if len(nq) <= 12:
            best = max(best, difflib.SequenceMatcher(None, nq, nt, autojunk=False).ratio())
    return best


def main():
    ap = argparse.ArgumentParser(description="Verify outline against source material")
    ap.add_argument("outline")
    ap.add_argument("--entries", default=os.path.join("out", "merge", "entries.jsonl"))
    ap.add_argument("--ranking", default=os.path.join("out", "rank_final", "ranking.json"))
    ap.add_argument("--asr", default=os.path.join("out", "asr"))
    ap.add_argument("--report", default=os.path.join("out", "verify-report.md"))
    ap.add_argument("--threshold", type=float, default=0.75)
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args()

    with open(args.outline, "r", encoding="utf-8") as f:
        md = f.read()
    entries = load_jsonl(args.entries) if os.path.exists(args.entries) else []
    valid_ids = {e["id"] for e in entries}
    used_ids = extract_ids(md)
    unknown = sorted(used_ids - valid_ids) if valid_ids else []

    core_uncovered = []
    if args.ranking and os.path.exists(args.ranking):
        with open(args.ranking, "r", encoding="utf-8") as f:
            rk = json.load(f)
        for c in rk.get("clusters", []):
            if c.get("tier") == "核心":
                if not (set(c.get("ids", [])) & used_ids):
                    core_uncovered.append(c.get("knowledge_point", "?"))

    asr_texts = load_asr(args.asr)
    quotes = find_quotes(md)
    qrows = []
    for ln, q in quotes:
        if asr_texts:
            r = best_ratio(q, asr_texts)
            status = "ok" if r >= args.threshold else "check"
        else:
            r = None
            status = "no-asr"
        qrows.append((ln, q, r, status))

    lines = ["# 提纲核验报告", ""]
    lines.append(f"- 提纲：{os.path.basename(args.outline)}（字符数 {len(md)}）")
    lines.append(f"- 引用 id：{len(used_ids)} 个；不存在的 id：{len(unknown)}")
    if unknown:
        lines.append("  - " + ", ".join(unknown))
    lines.append(f"- 核心簇未被提纲覆盖：{len(core_uncovered)}")
    for t in core_uncovered:
        lines.append(f"  - {t}")
    lines.append(f"- 老师原话引文：{len(quotes)} 条（阈值 {args.threshold}）")
    for ln, q, r, status in qrows:
        rs = "n/a" if r is None else f"{r:.2f}"
        lines.append(f"  - [{'OK' if status=='ok' else status}] L{ln} ({rs}) {q}")
    lines.append("")
    report_text = "\n".join(lines)
    os.makedirs(os.path.dirname(os.path.abspath(args.report)), exist_ok=True)
    with open(args.report, "w", encoding="utf-8") as f:
        f.write(report_text)
    print(report_text)

    bad = bool(unknown) or bool(core_uncovered)
    if args.strict and bad:
        sys.exit(1)


if __name__ == "__main__":
    main()
