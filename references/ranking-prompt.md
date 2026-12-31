# 排序 rubric 与输出结构

`scripts/rank_model.py` 里内置的提示词与本文件保持同步；需要手工调整时改一处即可（脚本里的 `PROMPT_TEMPLATE`）。

## 输入

- `entries.jsonl`：`P###` 照片/教材页文字，`A###` 录音转写片段。
- 课程名、考试信息（题型、闭卷/开卷、题量等已知信息）。

## 任务

1. 把零散条目聚成「知识点簇」，每簇一个标题。
2. 给每簇打分、分档、排序，重点体现**老师本人强调的程度**。

## rubric

| 字段 | 含义 |
|---|---|
| `star_raw` | 老师的显式信号原文（「五颗星」「很重要」「一定会考」…）；没有就 `null` |
| `star_signal` | 五颗星=5，四颗星=4，三颗星=3，两颗星=2，一颗星=1；老师明说重要/必考=4；可能会考/注意=3；非重点/不用背=0；无信号=2.5 |
| `big_question_fit` | 0~1，是否适合出大题（简答/论述/辨析/材料分析） |
| `understanding_demand` | 0~1，要求理解/辨析/应用的程度 |
| `core_frame` | 0~1，是否属于课程主干框架 |
| `complete` | 0~1，材料是否完整（裁边、缺失给低分） |

```
score = 100 * (0.35*(star_signal/5) + 0.25*big_question_fit + 0.20*understanding_demand + 0.10*core_frame + 0.10*complete)
tier  = 核心 (>=75) / 支撑 (50~74) / 噪音 (<50)
```

## 硬规则

- 只用 entries 里出现的内容，不确定的写进 `uncertain`。
- 每个 id 恰好出现在一个簇的 `ids` 里。
- `evidence` 是从对应条目原文截取的片段（≤40 字，字面一致，不改写）。
- 簇按 `score` 从高到低排序，分数保留 1 位小数；簇数 15~45。

## 输出 JSON

```json
{
  "clusters": [
    {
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
    }
  ],
  "uncertain": [
    {"ids": ["A005"], "reason": "转写噪声/信息不足"}
  ]
}
```

## 说明

- 权重可以按课程/考试特点调整，但要让「老师信号」占主导，否则排出来的只是「教材章节目录」而不是「老师划的重点」。
- 拿到结果后用 `reconcile_rank.py` 检查覆盖率；缺失条目补跑一次再合并。
