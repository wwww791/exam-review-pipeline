# exam-review-pipeline

把「教材/课堂照片 + 课堂录音」变成一份**按老师重点排序、可背诵、可溯源、可核验**的期末复习提纲。

它是一套可复用的 agent skill：`SKILL.md` 是给 AI 助手的工作流说明，`scripts/` 是可直接运行的脚本，`references/` 是细则与核验清单。

## 它解决什么问题

- 照片一大堆、录音一个多小时，光看没重点；
- 老师的强调（“五颗星”“很重要”“一定会考”）散落在录音里，转写后还要翻；
- AI 生成的复习提纲常常「脑补」教材没有的话、把别的课知识混进来。

本流水线用「OCR + 转写 + 聚类打分 + 提纲核验」把它变成可核查的结果：每条知识点都能追到照片或录音，每句「老师原话」都会回查转写。

## 工作流程

```
素材/ (照片 + 录音)
  │  1. siliconflow_asr.py   → out/asr/*.txt
  │  2. baidu_ocr.py         → out/ocr/*.md
  ▼
 3. merge_entries.py         → out/merge/entries.jsonl   (P001.. / A001..)
  ▼
 4. rank_model.py            → out/rank/ranking.json     (聚类 + 打分 + 分档)
  ▼  5. reconcile_rank.py    → out/rank_final/ranking.json
  ▼  6. 写提纲                → 复习提纲.md
  ▼  7. verify_outline.py    → out/verify-report.md
```

## 安装

只依赖 Python 3.10+ 与两个包：

```bash
python -m pip install requests certifi
```

转写需要本机有 `ffmpeg`（`PATH` 里能找到，或设置 `FFMPEG_BIN`）。

## 快速开始

```bash
# 0. 素材放进 素材/（手机传文件：python scripts/lan_upload.py）
# 1. 转写（SiliconFlow）
export SILICONFLOW_API_KEY=<your-key>
python scripts/siliconflow_asr.py 素材/*.mp3 --out out/asr

# 2. OCR（百度智能云 PaddleOCR-VL）
export BAIDU_OCR_API_KEY=<your-key>
export BAIDU_OCR_SECRET_KEY=<your-secret>
python scripts/baidu_ocr.py 素材/*.jpg --out out/ocr
# 中断后继续：
python scripts/baidu_ocr.py --resume --out out/ocr

# 3. 合并条目
python scripts/merge_entries.py --ocr out/ocr --asr out/asr --out out/merge

# 4. 聚类打分（默认模型 deepseek-ai/DeepSeek-V4-Pro）
python scripts/rank_model.py --entries out/merge/entries.jsonl --out out/rank \
    --course "课程名" --exam-info "闭卷；9道大题；无选择填空"

# 5. 合并 / 补漏
python scripts/reconcile_rank.py --entries out/merge/entries.jsonl \
    --rankings out/rank/ranking.json --out out/rank_final

# 6. 按 references/outline-spec.md 写 复习提纲.md

# 7. 核验
python scripts/verify_outline.py 复习提纲.md \
    --entries out/merge/entries.jsonl --ranking out/rank_final/ranking.json \
    --asr out/asr --report out/verify-report.md
```

## 每个脚本做什么

| 脚本 | 作用 |
|---|---|
| `scripts/siliconflow_asr.py` | 调硅基流动 SenseVoice 批量转写；自动重编码 16k 单声道、超长切段（20 分钟）、已完成的跳过 |
| `scripts/baidu_ocr.py` | 调百度 PaddleOCR-VL 文档解析（提交→轮询→下载 markdown）；限流退避重试、`--resume` 续跑、写 manifest |
| `scripts/merge_entries.py` | 照片文本按文件名编号 `P001…`，转写按句切段编号 `A001…`，合成 `entries.jsonl` |
| `scripts/rank_model.py` | 用 LLM 聚类、按「老师星标/强调」rubric 打分排序，输出 `ranking.json/md` |
| `scripts/reconcile_rank.py` | 合并多次排序结果、并合共享 id 的簇、重算档位、报告未覆盖条目 |
| `scripts/verify_outline.py` | 核验提纲：引用 id 是否存在、核心簇是否覆盖、老师原话能否在转写里找到 |
| `scripts/lan_upload.py` | 局域网临时上传页，手机选文件传到 `素材/`（仅标准库） |

## 配置

| 环境变量 | 用途 |
|---|---|
| `BAIDU_OCR_API_KEY` / `BAIDU_OCR_SECRET_KEY` | 百度智能云 OCR 应用凭据（必需） |
| `SILICONFLOW_API_KEY` | 硅基流动 API Key（转写 + 排序模型） |
| `RANK_MODEL` | 覆盖排序模型名（默认 `deepseek-ai/DeepSeek-V4-Pro`） |
| `FFMPEG_BIN` | ffmpeg 可执行文件路径 |

脚本会把 token / 临时文件放在 `.tmp/`，`.gitignore` 已排除。

## 目录

```
exam-review-pipeline/
├── SKILL.md                    # agent 工作流说明（入口）
├── README.md
├── requirements.txt
├── .gitignore
├── LICENSE
├── scripts/
│   ├── baidu_ocr.py
│   ├── siliconflow_asr.py
│   ├── merge_entries.py
│   ├── rank_model.py
│   ├── reconcile_rank.py
│   ├── verify_outline.py
│   └── lan_upload.py
└── references/
    ├── workflow.md             # 详细步骤与排错
    ├── ranking-prompt.md       # 排序 rubric 与 JSON 结构
    ├── outline-spec.md         # 提纲格式与核验规则
    └── desensitization.md      # 发布前脱敏清单
```

## 作为 agent skill 使用

- **Claude Code / Codex / Cursor 等**：把本仓库放进 skills 目录（例如 `~/.claude/skills/exam-review-pipeline` 或 `~/.codex/skills/`），助手看到「照片 + 录音 → 复习提纲」类任务时会读取 `SKILL.md` 并按流程执行。
- **DSH**：放进 `~/.dsh/skills/exam-review-pipeline`（或 `DSH_HOME/skills/`）即可出现在技能列表里。
- **eHub / 其它 skill 管理器**：作为包含 `SKILL.md` 的目录导入。

## 成本与限制

- 转写按音频时长计费；OCR 按页计费，均以各厂商当前价格为准。
- LLM 单次上下文需能容纳全部条目文本（几十万字以内通常没问题）。
- ASR 有同音字误差；OCR 受拍摄角度/裁边影响。流水线会在提纲里标注不确定处，不替原文「补写」。
- 排序 rubric 面向「老师划重点」的考试；不适用于完全无老师信息的纯教材复习。

## 许可

MIT，见 `LICENSE`。
