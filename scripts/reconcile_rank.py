#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Merge one or more ranking.json outputs, deduplicate clusters sharing ids,
re-score tiers, and report entries not covered by any cluster.

Usage:
    python reconcile_rank.py --entries out/merge/entries.jsonl \
        --rankings out/rank/ranking.json out/rank_fix/ranking.json \
        --out out/rank_final
"""
import argparse
import json
import os
import sys


def tier_of(score):
    if score >= 75:
        return "核心"
    if score >= 50:
        return "支撑"
    return "噪音"


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_entries(path):
    out = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


class UF:
    def __init__(self, ids):
        self.p = {i: i for i in ids}

    def find(self, x):
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def merge_rankings(clusters, valid_ids):
    # normalize ids
    for c in clusters:
        c["ids"] = [i for i in c.get("ids", []) if i in valid_ids]
    clusters = [c for c in clusters if c.get("ids")]
    all_ids = sorted({i for c in clusters for i in c["ids"]})
    uf = UF(all_ids)
    owner = {}
    for c in clusters:
        ids = c["ids"]
        for i in ids:
            if i in owner:
                uf.union(owner[i], i)
            else:
                owner[i] = i
        # every id of one cluster belongs together
        for i in ids[1:]:
            uf.union(ids[0], i)
    groups = {}
    for c in clusters:
        r = uf.find(c["ids"][0])
        groups.setdefault(r, []).append(c)

    merged = []
    for members in groups.values():
        ids = sorted({i for c in members for i in c["ids"]})
        # prefer cluster with most ids, then highest score
        primary = max(members, key=lambda c: (len(c.get("ids", [])), c.get("score") or 0))
        score = max((c.get("score") or 0) for c in members)
        ev = []
        for c in members:
            for x in c.get("evidence", []) or []:
                if x not in ev:
                    ev.append(x)
        m = dict(primary)
        m["ids"] = ids
        m["score"] = round(float(score), 1)
        m["tier"] = tier_of(m["score"])
        m["evidence"] = ev
        m["merged_from"] = len(members)
        merged.append(m)
    merged.sort(key=lambda c: -(c.get("score") or 0))
    for i, c in enumerate(merged, 1):
        c["rank"] = i
    return merged


def write_md(clusters, missing, path):
    lines = ["# 排序结果（合并后）", ""]
    for c in clusters:
        ids = ", ".join(c.get("ids", []))
        lines.append(f"## {c.get('rank')}. {c.get('knowledge_point','')}")
        lines.append(f"- 星级信号：{c.get('star_raw')}（star_signal={c.get('star_signal')}）")
        lines.append(f"- 分数：{c.get('score')}　档位：{c.get('tier')}")
        lines.append(f"- 来源：{ids}")
        if c.get("evidence"):
            lines.append("- 证据：" + "；".join(c["evidence"]))
        if c.get("note"):
            lines.append(f"- 备注：{c['note']}")
        lines.append("")
    if missing:
        lines.append("## 未覆盖条目")
        lines.append(", ".join(missing))
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main():
    ap = argparse.ArgumentParser(description="Reconcile multiple ranking.json files")
    ap.add_argument("--entries", default=os.path.join("out", "merge", "entries.jsonl"))
    ap.add_argument("--rankings", nargs="+", required=True)
    ap.add_argument("--out", default=os.path.join("out", "rank_final"))
    ap.add_argument("--strict", action="store_true", help="有未覆盖条目时退出码 2")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    entries = load_entries(args.entries)
    valid_ids = {e["id"] for e in entries}
    clusters = []
    uncertain = []
    for rp in args.rankings:
        d = load_json(rp)
        if isinstance(d, list):
            clusters.extend(d)
        else:
            clusters.extend(d.get("clusters", []))
            uncertain.extend(d.get("uncertain", []) or [])
    merged = merge_rankings(clusters, valid_ids)
    covered = {i for c in merged for i in c["ids"]}
    missing = sorted(valid_ids - covered)
    stats = {
        "clusters": len(merged),
        "entries": len(entries),
        "covered": len(covered),
        "missing": missing,
    }
    with open(os.path.join(args.out, "ranking.json"), "w", encoding="utf-8") as f:
        json.dump({"clusters": merged, "uncertain": uncertain, "stats": stats}, f,
                  ensure_ascii=False, indent=2)
    write_md(merged, missing, os.path.join(args.out, "ranking.md"))
    print(f"clusters={len(merged)} covered={len(covered)}/{len(entries)} missing={len(missing)}")
    if missing:
        print("missing ids:", ", ".join(missing))
    if args.strict and missing:
        sys.exit(2)


if __name__ == "__main__":
    main()
