# 详细流程与排错

## 0. 准备

```bash
python -m pip install requests certifi
```

工作目录约定（所有命令都在工作目录下执行）：

```
<work>/
├── 素材/            # 用户上传的原始照片、录音（不入库）
├── out/
│   ├── ocr/         # 照片 OCR 结果
│   ├── asr/         # 录音转写结果
│   ├── merge/       # entries.jsonl
│   └── rank_final/  # ranking.json / ranking.md
└── 复习提纲.md
```

手机传文件：`python scripts/lan_upload.py --port 8765 --dest 素材`，手机连同一个 Wi-Fi 打开
`http://<电脑局域网IP>:8765` 选文件上传。也可以直接复制到 `素材/`。

## 1. 转写（SiliconFlow）

- 模型默认 `FunAudioLLM/SenseVoiceSmall`（中文、便宜、够用），可用 `--model` 换成其它同接口模型。
- 上限：单次 50 MB、约 1 小时。脚本对超限文件自动切成 20 分钟一段分别转写后拼回。
- 统一重编码为 16k 单声道 48k MP3，体积小且兼容性好。
- 输出 `out/asr/<文件名>.txt`（纯文本）和 `.json`（元数据）。已存在且非空的 `.txt` 会跳过，可反复跑。
- 结果里夹杂英文标记（如 `NOISE`、`BGM`）属正常现象。

排错：
- `ffmpeg` 找不到 → 设置 `FFMPEG_BIN` 指向 ffmpeg 可执行文件。
- HTTP 4xx/5xx → 打印在控制台，检查 Key、额度、模型名。
- 控制台乱码 → 是 Windows 终端编码问题；文件本身是 UTF-8，用编辑器/读文件工具查看即可。

## 2. 照片 OCR（Baidu PaddleOCR-VL）

- 服务：百度智能云「文档解析（PaddleOCR-VL）」，接口为异步任务：提交 → 轮询 → 下载 markdown。
- 限制：单图 ≤ 10MB、≤ 8192 像素；提交 QPS 约 2。
- 凭据：环境变量 `BAIDU_OCR_API_KEY` / `BAIDU_OCR_SECRET_KEY`（或 `.tmp/baidu_keys.json`）。
- token 自动缓存到 `.tmp/baidu_token.json`（30 天有效）。
- 限流（`error_code=4`）与 429/5xx 自动退避重试；中途失败后 `--resume` 只补缺的文件。
- 先拿 8–12 张预览确认质量，再跑全量。

排错：
- `SSL CERTIFICATE_VERIFY_FAILED` → 脚本已使用 `certifi.where()` 作为 CA 包；仍失败时检查系统代理/镜像。
- `error_code=4` 连续出现 → 降低并发（本脚本串行提交）、等几分钟再 `--resume`。
- 某张照片识别结果特别短（几十到几百字）→ 多半是原图被裁边，标注该页为「照片不完整」，不要脑补。

## 3. 合并

`merge_entries.py` 把 `out/ocr/*.md` 按文件名排序编号为 `P001…`，把 `out/asr/*.txt` 按句子切成约 380 字一段编号为 `A001…`。
输出 `out/merge/entries.jsonl`，每行 `{id, type, source, chars, text}`。

## 4. 聚类打分

- 默认模型 `deepseek-ai/DeepSeek-V4-Pro`；文本太长时换上下文更大的模型或用 `RANK_MODEL` 指定。
- 需求是「老师怎么说就怎么排」，所以 prompt 强制：星级信号只能来自原文原话，没有就 `null`。
- 输出：`raw_response.json`、`ranking_content.txt`、`ranking.json`、`ranking.md`、`prompt_to_send.txt`。
- 模型偶发漏掉少数 id 或重复 id 属正常，用第 5 步补一次或人工修。

## 5. 对账

`reconcile_rank.py` 合并多次排序结果：共享任一 id 的簇自动并成一个簇（取 id 最多/分数最高的作主），重算档位，并列出没有被任何簇覆盖的条目。
看到缺失 id 时，再跑一次 `rank_model.py --out out/rank_fix`，把要求改成「只处理这些缺失 id」或人工补簇，然后再次合并。

## 6. 写提纲

见 `references/outline-spec.md`。要点：
- 按老师信号分档；同档并列。
- 每条给出处 id、老师原话（有就写）、可直接背的短要点。
- 老师没说的内容（例如「开卷/闭卷」「一定会考」）不要写进提纲。

## 7. 核验

`verify_outline.py` 检查：
1. 提纲里引用的 `P###` / `A###` 编号是否存在；
2. 排序里的「核心」簇是否被提纲覆盖；
3. 每句「老师原话」能否在 ASR 文本里模糊找到（相似度阈值 `--threshold`，默认 0.75）。

报告写到 `out/verify-report.md`，标 `check` 的引文需人工复核：要么改回原话，要么删掉，要么标注「按上下文还原」。
