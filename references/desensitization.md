# 发布前脱敏清单

把本 skill 发布到公开仓库（GitHub / Gitee / eHub 等）之前逐项打勾。

## 绝对不能出现

- [ ] API Key / Secret / AppKey / Access Token / Bearer 字符串（百度、SiliconFlow 等）
- [ ] `.env`、`.tmp/`、`baidu_keys.json`、`siliconflow_key.txt`、`baidu_token.json`
- [ ] Cookie、Session、账号密码、手机号、邮箱
- [ ] 真实姓名、学号、班级、学校、单位、教师姓名、同学合影/聊天截图
- [ ] 本地用户名 / 绝对路径（如 `D:\...`、`C:\Users\<name>`）
- [ ] 学生的原始照片、录音、OCR 文本、转写文本、`out/`、`素材/`
- [ ] 具体课程的专有内容（教材原文、老师原话、考试真题）

## 代码里要检查

```bash
grep -rnE "(sk-|Bearer |api_key|secret|password|token)" --include="*.py" --include="*.md" .
grep -rnE "[A-Za-z]:[\\\\/]" .
grep -rnE "https?://" .
```

- 密钥只从环境变量读取；任何默认值都不能是真实密钥。
- 默认路径只能是相对路径（`out/…`、`素材/`、`.tmp/`）。
- 示例里用占位符：`<YOUR_API_KEY>`、`<课程名>`、`<本机 IP>`。

## 文档与示例

- 提示词、模板、文档里用通用说法：「课程名」「老师原话」「某门课」，不要写具体真实课程。
- 示例 JSON / 示例提纲用虚构内容（如「示例课程」「知识点 A」）。
- 截图/日志如果贴出来，先打码（姓名、账号、密钥、路径）。

## 提交前

```bash
git status            # 确认没有把 素材/ out/ .tmp/ .env 加进来
git ls-files          # 再扫一遍文件清单
```

`.gitignore` 已包含：`.env`、`.tmp/`、`素材/`、`out/`、`__pycache__/`、`*.pyc`、`*.log`。
