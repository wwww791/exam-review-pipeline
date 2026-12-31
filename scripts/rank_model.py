#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cluster raw entries (photos + lecture audio) into topics and score them.

Calls an OpenAI-compatible chat/completions endpoint (default: SiliconFlow).
The rubric and output schema live in references/ranking-prompt.md (mirrored in
PROMPT_TEMPLATE below).

Usage:
    export SILICONFLOW_API_KEY=...
    python rank_model.py --entries out/merge/entries.jsonl --out out/rank \
        --course "课程名" --exam-info "闭卷；9道大题；无选择填空"
"""
import argparse
import json
import os
import re
import sys

import requests
import certifi

API = "https://api.siliconflow.cn/v1/chat/completions"
DEFAULT_MODEL = "deepseek-ai/DeepSeek-V4-Pro"
VERIFY = certifi.where()

PROMPT_TEMPLATE = """你是期末复习资料分析助手。下面给你一门课的原始材料，由两类条目组成：
- P### 照片/教材页文字（OCR，可能有错字或裁边）
- A### 课堂录音转写（ASR，可能有同音字、口语填充、识别噪声；意思清楚时按语义理解，不放过关键信号）

课程：{course}
考试信息：{exam_info}

【任务】
1) 把条目聚类成「知识点簇」（同一知识点在照片和录音里的零散内容合到一簇），每簇给一个标题。
2) 依据下面 rubric 给每簇评分并排序，重点体现**老师本人强调的程度**。

【rubric】
- star_raw：老师对这块内容的显式信号原文（如「五颗星」「这个很重要」「一定会考」「极有可能出」「非重点」）。没有明确信号就写 null——禁止用你自己的判断冒充老师原话。
- star_signal：五颗星=5，四颗星=4，三颗星=3，两颗星=2，一颗星=1；「老师说重要/重点/必考/肯定会出」=4；「可能会考/要注意」=3；「非重点/不用背/不考」=0；无信号=2.5。
- big_question_fit：0~1，老师是否说它适合出大题（简答/论述/辨析/材料分析）。
- understanding_demand：0~1，要求理解/辨析/会应用的程度，纯背诵可低。
- core_frame：0~1，是否属于课程主干框架（章节核心概念、总纲）。
- complete：0~1，材料是否完整（有裁边、缺失可给低分）。
- score = 100 * (0.35*(star_signal/5) + 0.25*big_question_fit + 0.20*understanding_demand + 0.10*core_frame + 0.10*complete)
- tier：核心 score>=75；支撑 50–74；噪音 <50。

【硬规则】
- 只能使用下面 entries 里出现的内容；不确定就写进 uncertain，不编造。
- 每个 id 恰好出现在一个簇的 ids 里（全部条目都要覆盖）。
- evidence 必须是从对应条目原文截取的片段（≤40字，字面一致，不改写）。
- 簇按 score 从高到低排序；score 保留 1 位小数。
- 知识点簇数量控制在 15~45 个。

【输出 JSON，不要多余解释】
{{
  "clusters": [
    {{
      "knowledge_point": "标题",
      "ids": ["P001", "A012"],
      "star_raw": "老师原话或 null",
      "star_signal": 4.0,
      "big_question_fit": 0.9,
      "understanding_demand": 0.8,
      "core_frame": 0.9,
      "complete": 0.8,
      "score": 81.2,
      "tier": "核心",
      "evidence": ["原文片段"],
      "note": "一句话说明"
    }}
  ],
  "uncertain": [
    {{"ids": ["A005"], "reason": "转写噪声/内容不完整，无法判断"}}
  ]
}}

【entries】
{entries}
"""


def load_key(key=None):
    if key:
        return key
    k = os.environ.get("SILICONFLOW_API_KEY")
    if k:
        return k.strip()
    p = os.path.join(os.getcwd(), ".tmp", "siliconflow_key.txt")
    if os.path.exists(p):
        with open(p, "r", encoding="utf-8") as f:
            k = f.read().strip()
        if k:
            return k
    raise SystemExit("缺少 SILICONFLOW_API_KEY")


def load_entries(path):
    entries = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                entries.append(json.loads(line))
    return entries


def build_prompt(entries, course, exam_info):
    lines = []
    for e in entries:
        lines.append(f"### {e['id']} [{e.get('type','')}] {e.get('source','')}\n{e['text']}")
    return PROMPT_TEMPLATE.format(
        course=course or "（未提供）",
        exam_info=exam_info or "（未提供）",
        entries="\n\n".join(lines),
    )


def strip_json(content):
    c = content.strip()
    c = re.sub(r"^```(?:json)?\s*", "", c)
    c = re.sub(r"\s*```$", "", c)
    start = c.find("{")
    end = c.rfind("}")
    if start >= 0 and end > start:
        c = c[start:end + 1]
    return json.loads(c)


def call_llm(api, key, model, prompt, max_tokens, timeout, temperature):
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": False,
    }
    r = requests.post(
        api,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json=body,
        verify=VERIFY,
        timeout=timeout,
    )
    if r.status_code != 200:
        raise RuntimeError(f"LLM HTTP {r.status_code}: {r.text[:500]}")
    return r.json()


def write_md(clusters, path):
    lines = ["# 排序结果", ""]
    for i, c in enumerate(clusters, 1):
        ids = ", ".join(c.get("ids", []))
        lines.append(f"## {i}. {c.get('knowledge_point','')}")
        lines.append(f"- 星级信号：{c.get('star_raw')}（star_signal={c.get('star_signal')}）")
        lines.append(f"- 分数：{c.get('score')}　档位：{c.get('tier')}")
        lines.append(f"- 来源：{ids}")
        if c.get("evidence"):
            lines.append("- 证据：" + "；".join(c["evidence"]))
        if c.get("note"):
            lines.append(f"- 备注：{c['note']}")
        lines.append("")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main():
    ap = argparse.ArgumentParser(description="Cluster and rank entries with an LLM")
    ap.add_argument("--entries", default=os.path.join("out", "merge", "entries.jsonl"))
    ap.add_argument("--out", default=os.path.join("out", "rank"))
    ap.add_argument("--model", default=None)
    ap.add_argument("--api", default=API)
    ap.add_argument("--key", default=None)
    ap.add_argument("--course", default="")
    ap.add_argument("--exam-info", default="")
    ap.add_argument("--max-tokens", type=int, default=32000)
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--temperature", type=float, default=0.2)
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    entries = load_entries(args.entries)
    key = load_key(args.key)
    model = args.model or os.environ.get("RANK_MODEL") or DEFAULT_MODEL
    prompt = build_prompt(entries, args.course, args.exam_info)
    with open(os.path.join(args.out, "prompt_to_send.txt"), "w", encoding="utf-8") as f:
        f.write(prompt)
    print(f"entries={len(entries)} prompt_chars={len(prompt)} model={model}", flush=True)
    resp = call_llm(args.api, key, model, prompt, args.max_tokens, args.timeout, args.temperature)
    with open(os.path.join(args.out, "raw_response.json"), "w", encoding="utf-8") as f:
        json.dump(resp, f, ensure_ascii=False, indent=2)
    content = resp["choices"][0]["message"]["content"]
    with open(os.path.join(args.out, "ranking_content.txt"), "w", encoding="utf-8") as f:
        f.write(content)
    data = strip_json(content)
    clusters = data.get("clusters", [])
    clusters.sort(key=lambda c: -(c.get("score") or 0))
    data["clusters"] = clusters
    with open(os.path.join(args.out, "ranking.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    write_md(clusters, os.path.join(args.out, "ranking.md"))
    usage = resp.get("usage", {})
    print(f"clusters={len(clusters)} uncertain={len(data.get('uncertain', []))} "
          f"usage={usage.get('prompt_tokens')}/{usage.get('completion_tokens')}")


if __name__ == "__main__":
    main()
