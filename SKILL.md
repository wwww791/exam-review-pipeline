---
name: exam-review-pipeline
description: 用「教材/课堂照片 + 课堂录音」产出按老师重点排序的期末复习提纲，并能逐条对账原文与老师原话。用户给出一批课程照片或扫描页、课堂录音/转写，要求划重点、排优先级、出背诵提纲、核对提纲是否忠于原文时使用。
---

# 期末复习提纲流水线

把散乱的课程材料变成一份**可背诵、可溯源、可核验**的复习提纲。

## 输入 / 输出

| 输入 | 产出 |
|---|---|
| 教材或板书照片（N 张） | `out/ocr/*.md`（逐张 OCR 文本） |
| 课堂录音（mp3 / wav / m4a …） | `out/asr/*.txt`（转写文本） |
| 考试信息（题型、范围、老师提示） | `out/merge/entries.jsonl`（统一条目） |
| | `out/rank_final/ranking.{json,md}`（聚类 + 打分排序） |
| | `复习提纲.md`（背诵版）+ 核验报告 |

## 铁律

1. **证据优先**：星级、重要度、老师原话只取自输入原文；找不到就写 null / 留空，不猜、不补。
2. **每条可溯源**：知识点标注来源 id（`P001…` 照片条目，`A001…` 录音条目）。
3. **同层平行**：同一重要程度放同一档，档内不分先后；跨档必须按老师信号强弱排。
4. **引用必须核验**：写进提纲的“老师原话”必须能在转写里对上；对不上就改或删，并标注 ASR 噪声。
5. **忠于原文**：提纲条目必须能在 OCR / 转写里找到依据；照片裁边、识别不清要标注，不脑补。
6. **脱敏**：对外发布前去掉姓名、学号、单位、账号、密钥、绝对路径、课程专有内容。

## 流程总览

0. 建工作目录（见 `references/workflow.md`）
1. 音频转写 → `scripts/siliconflow_asr.py`
2. 照片 OCR → `scripts/baidu_ocr.py`
3. 合并成条目 → `scripts/merge_entries.py`
4. 聚类 + 打分排序 → `scripts/rank_model.py`
5. 对账 / 补漏 → `scripts/reconcile_rank.py`
6. 写提纲 → 按 `references/outline-spec.md`
7. 核验 → `scripts/verify_outline.py`

### 0. 工作目录

```
<work>/
├── 素材/            # 用户上传的照片 / 录音（不提交）
├── out/ocr/         # PaddleOCR-VL 产出
├── out/asr/         # 转写产出
├── out/merge/       # entries.jsonl
├── out/rank_final/  # ranking.json / ranking.md
└── 复习提纲.md
```

### 1. 音频转写（硅基流动 SenseVoice）

```bash
export SILICONFLOW_API_KEY=...
python scripts/siliconflow_asr.py 素材/录音1.mp3 素材/录音2.mp3 --out out/asr
```

- 超 50MB 或超 55 分钟自动切成 20 分钟一段；16k 单声道重编码。
- ffmpeg 不在 PATH 时设 `FFMPEG_BIN=/path/to/ffmpeg`。

### 2. 照片 OCR（百度智能云 PaddleOCR-VL）

```bash
export BAIDU_OCR_API_KEY=...
export BAIDU_OCR_SECRET_KEY=...
python scripts/baidu_ocr.py 素材/*.jpg --out out/ocr
python scripts/baidu_ocr.py --resume --out out/ocr
```

- 限流（error_code=4）自动退避重试；中断后用 `--resume` 接着跑。
- 先抽 8–12 张预览，确认清晰、方向正确再全量。
- 输出 `<stem>.md` / `<stem>.json` / `manifest.json`。

### 3. 合并条目

```bash
python scripts/merge_entries.py --ocr out/ocr --asr out/asr --out out/merge
```

生成 `entries.jsonl`：照片 `P001…`，录音 `A001…`（按 ~380 字切段）。

### 4. 聚类打分

```bash
python scripts/rank_model.py \
  --entries out/merge/entries.jsonl \
  --out out/rank \
  --course "课程名" \
  --exam-info "闭卷/开卷、题型、题量等已知信息"
```

- rubric 与输出 JSON 结构见 `references/ranking-prompt.md`。
- 默认模型 `deepseek-ai/DeepSeek-V4-Pro`，可用 `--model` 或 `RANK_MODEL` 覆盖。
- 只依据原文：`star_raw` 无明确信号就为 null；`evidence` 必须是输入原文子串。

### 5. 对账 / 合并多次排序

```bash
python scripts/reconcile_rank.py --entries out/merge/entries.jsonl \
  --rankings out/rank/ranking.json out/rank_fix/ranking.json \
  --out out/rank_final
```

- 合并多次排序、并合共享 id 的簇、按分数排序；
- 报告未覆盖的条目（缺失 id）。

### 6. 写提纲

按 `references/outline-spec.md`：
- 档位以老师给的信号为准（五颗星 → 老师明说重要 → 次重点 → 不考 / 不用背）；
- 每条：标题（来源 id）→ 老师原话（如适用）→ 背诵要点（短句、编号）；
- 同档并列，不强行排名。

### 7. 核验

```bash
python scripts/verify_outline.py 复习提纲.md \
  --entries out/merge/entries.jsonl \
  --ranking out/rank_final/ranking.json \
  --asr out/asr \
  --report out/verify-report.md
```

检查：提纲引用的 id 是否存在、核心簇是否被覆盖、`老师原话` 引文能否在转写中找到。

## 凭据与敏感信息

- 只从环境变量读取：`BAIDU_OCR_API_KEY`、`BAIDU_OCR_SECRET_KEY`、`SILICONFLOW_API_KEY`。
- 不要把密钥、`.env`、`.tmp/`、`素材/`、`out/` 提交进仓库。
- 发布到公开仓库前过一遍 `references/desensitization.md`。

## 参考

- `references/workflow.md`：详细步骤与排错
- `references/ranking-prompt.md`：排序 rubric 与 JSON 结构
- `references/outline-spec.md`：提纲格式与核验规则
- `references/desensitization.md`：发布前脱敏清单
