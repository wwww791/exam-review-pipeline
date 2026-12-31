#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Batch audio transcription via SiliconFlow (SenseVoice / compatible models).

- Re-encodes audio to 16k mono MP3 with ffmpeg.
- Splits long recordings (> 50MB or > 55 min) into 20-minute chunks.
- Writes <stem>.txt (plain text) and <stem>.json (metadata) into --out.

Usage:
    export SILICONFLOW_API_KEY=...
    python siliconflow_asr.py 素材/*.mp3 --out out/asr
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

import requests
import certifi

API = "https://api.siliconflow.cn/v1/audio/transcriptions"
DEFAULT_MODEL = "FunAudioLLM/SenseVoiceSmall"
VERIFY = certifi.where()
MAX_BYTES = 45 * 1024 * 1024
MAX_SECONDS = 3300
CHUNK_SECONDS = 1200


def ffmpeg_bin():
    return os.environ.get("FFMPEG_BIN") or "ffmpeg"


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
    raise SystemExit("缺少 SILICONFLOW_API_KEY（环境变量或 .tmp/siliconflow_key.txt）")


def probe_duration(path):
    """Return duration in seconds by parsing ffmpeg -i stderr (no ffprobe needed)."""
    r = subprocess.run([ffmpeg_bin(), "-i", path], capture_output=True)
    text = (r.stderr or b"").decode("utf-8", "replace")
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if not m:
        return None
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


def to_mp3(src, dst, start=None, duration=None, bitrate="48k"):
    cmd = [ffmpeg_bin(), "-y", "-loglevel", "error"]
    if start is not None:
        cmd += ["-ss", str(start)]
    cmd += ["-i", src]
    if duration is not None:
        cmd += ["-t", str(duration)]
    cmd += ["-vn", "-ac", "1", "-ar", "16000", "-b:a", bitrate, dst]
    subprocess.run(cmd, check=True)


def call_api(api_key, model, audio_path, language=None):
    with open(audio_path, "rb") as f:
        files = {"file": (os.path.basename(audio_path), f, "audio/mpeg")}
        data = {"model": model}
        if language:
            data["language"] = language
        r = requests.post(
            API,
            headers={"Authorization": f"Bearer {api_key}"},
            files=files,
            data=data,
            verify=VERIFY,
            timeout=1800,
        )
    if r.status_code != 200:
        raise RuntimeError(f"ASR HTTP {r.status_code}: {r.text[:500]}")
    try:
        j = r.json()
    except Exception:
        raise RuntimeError("ASR 响应不是 JSON: " + r.text[:300])
    return r.content.decode("utf-8", "replace"), j


def transcribe_file(api_key, model, path, out_dir, language, tmp_dir=None):
    stem = os.path.splitext(os.path.basename(path))[0]
    txt_path = os.path.join(out_dir, stem + ".txt")
    json_path = os.path.join(out_dir, stem + ".json")
    if os.path.exists(txt_path) and os.path.getsize(txt_path) > 0:
        print(f"  skip {stem}")
        return
    size = os.path.getsize(path)
    dur = probe_duration(path)
    work = tempfile.mkdtemp(prefix="asr_", dir=tmp_dir)
    try:
        chunks = []
        if (dur is None) or (dur <= MAX_SECONDS and size <= MAX_BYTES):
            mp3 = os.path.join(work, "full.mp3")
            to_mp3(path, mp3)
            if os.path.getsize(mp3) <= MAX_BYTES:
                chunks = [(None, None, mp3, 0.0)]
            else:
                dur = dur or 0.0
        if not chunks:
            total = dur or 0.0
            start = 0.0
            idx = 0
            while start < total:
                idx += 1
                mp3 = os.path.join(work, f"part{idx:02d}.mp3")
                to_mp3(path, mp3, start=start, duration=CHUNK_SECONDS)
                chunks.append((start, CHUNK_SECONDS, mp3, None))
                start += CHUNK_SECONDS
        parts = []
        metas = []
        base = 0.0
        for (start, cdur, mp3, _) in chunks:
            if cdur is None and dur:
                cdur = dur
            text, resp = call_api(api_key, model, mp3, language)
            parts.append(text.strip())
            metas.append({
                "start_sec": base,
                "duration_sec": cdur,
                "chars": len(text.strip()),
                "model": model,
            })
            base += cdur or 0.0
        full_text = "\n".join(parts)
        with open(txt_path, "w", encoding="utf-8") as f:
            f.write(full_text)
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump({
                "file": os.path.basename(path),
                "duration_sec": dur,
                "model": model,
                "segments": metas,
                "chars": len(full_text),
            }, f, ensure_ascii=False, indent=2)
        print(f"  ok {stem}: {len(full_text)} chars, {len(chunks)} chunk(s)")
    finally:
        try:
            for n in os.listdir(work):
                os.remove(os.path.join(work, n))
            os.rmdir(work)
        except Exception:
            pass


def collect(paths):
    out = []
    for p in paths:
        if os.path.isdir(p):
            for n in sorted(os.listdir(p)):
                if n.lower().endswith((".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".wma")):
                    out.append(os.path.join(p, n))
        elif os.path.isfile(p):
            out.append(p)
        else:
            print(f"[warn] 不存在：{p}", file=sys.stderr)
    return out


def main():
    ap = argparse.ArgumentParser(description="SiliconFlow audio transcription")
    ap.add_argument("audio", nargs="*", help="音频文件或目录")
    ap.add_argument("--out", default=os.path.join("out", "asr"))
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--language", default=None, help="可选：zh / en / auto 等")
    ap.add_argument("--key", default=None)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    files = collect(args.audio)
    if not files:
        ap.error("没有找到音频文件")
    key = load_key(args.key)
    for i, f in enumerate(files, 1):
        print(f"[{i}/{len(files)}] {os.path.basename(f)}", flush=True)
        try:
            transcribe_file(key, args.model, f, args.out, args.language)
        except Exception as e:
            print(f"  FAIL: {e}", flush=True)
    print("全部完成")


if __name__ == "__main__":
    main()
