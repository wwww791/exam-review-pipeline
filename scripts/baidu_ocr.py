#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Baidu PaddleOCR-VL batch OCR.

Submit each image to the Baidu "文档解析（PaddleOCR-VL）" task API and poll
until a markdown result is available.

Usage:
    export BAIDU_OCR_API_KEY=...
    export BAIDU_OCR_SECRET_KEY=...
    python baidu_ocr.py 素材/*.jpg --out out/ocr

Resume an interrupted batch with:
    python baidu_ocr.py --resume --out out/ocr
"""
import argparse
import base64
import hashlib
import json
import os
import sys
import time

import requests
import certifi

TOKEN_URL = "https://aip.baidubce.com/oauth/2.0/token"
SUBMIT_URL = "https://aip.baidubce.com/rest/2.0/brain/online/v2/paddle-vl-parser/task"
QUERY_URL = "https://aip.baidubce.com/rest/2.0/brain/online/v2/paddle-vl-parser/task/query"
MAX_IMAGE_BYTES = 10 * 1024 * 1024
VERIFY = certifi.where()
HERE = os.path.abspath(os.path.dirname(__file__))


def _tmp_dir():
    d = os.path.join(os.getcwd(), ".tmp")
    os.makedirs(d, exist_ok=True)
    return d


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_keys(api_key=None, secret_key=None):
    if api_key and secret_key:
        return api_key, secret_key
    env_api = os.environ.get("BAIDU_OCR_API_KEY")
    env_secret = os.environ.get("BAIDU_OCR_SECRET_KEY")
    if env_api and env_secret:
        return env_api, env_secret
    keys_path = os.path.join(_tmp_dir(), "baidu_keys.json")
    if os.path.exists(keys_path):
        with open(keys_path, "r", encoding="utf-8") as f:
            k = json.load(f)
        api_key = api_key or k.get("api_key")
        secret_key = secret_key or k.get("secret_key")
    if not (api_key and secret_key):
        raise SystemExit(
            "缺少百度 OCR 凭据：设置环境变量 BAIDU_OCR_API_KEY / BAIDU_OCR_SECRET_KEY，"
            "或在 .tmp/baidu_keys.json 写入 {\"api_key\":\"...\",\"secret_key\":\"...\"}"
        )
    return api_key, secret_key


def get_token(api_key, secret_key, force=False):
    token_path = os.path.join(_tmp_dir(), "baidu_token.json")
    if not force and os.path.exists(token_path):
        try:
            with open(token_path, "r", encoding="utf-8") as f:
                t = json.load(f)
            if t.get("access_token") and t.get("expires_at", 0) > time.time() + 60:
                return t["access_token"]
        except Exception:
            pass
    r = requests.post(
        TOKEN_URL,
        params={
            "grant_type": "client_credentials",
            "client_id": api_key,
            "client_secret": secret_key,
        },
        verify=VERIFY,
        timeout=60,
    )
    r.raise_for_status()
    d = r.json()
    if "access_token" not in d:
        raise RuntimeError(f"获取百度 access_token 失败：{d}")
    d["expires_at"] = time.time() + int(d.get("expires_in", 2592000))
    with open(token_path, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
    return d["access_token"]


def _post(url, token, data, timeout=120, attempts=6):
    """POST with retry/backoff for transient HTTP and rate-limit errors."""
    last = None
    for attempt in range(attempts):
        try:
            r = requests.post(
                url,
                params={"access_token": token},
                data=data,
                verify=VERIFY,
                timeout=timeout,
            )
        except requests.RequestException as e:
            last = e
            time.sleep(3 + attempt * 4)
            continue
        if r.status_code in (429, 502, 503, 504):
            last = RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
            time.sleep(3 + attempt * 4)
            continue
        try:
            j = r.json()
        except Exception:
            raise RuntimeError(f"非 JSON 响应 HTTP {r.status_code}: {r.text[:300]}")
        if j.get("error_code") == 4:
            last = RuntimeError(f"限流 error_code=4: {j}")
            time.sleep(3 + attempt * 4)
            continue
        return j
    raise RuntimeError(f"重试 {attempts} 次仍失败：{last}")


def submit(token, image_path):
    if os.path.getsize(image_path) > MAX_IMAGE_BYTES:
        raise RuntimeError(f"图片超过 10MB：{image_path}")
    with open(image_path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    data = {
        "file_data": b64,
        "file_name": os.path.basename(image_path),
        "file_type": 1,
    }
    j = _post(SUBMIT_URL, token, data)
    if j.get("error_code"):
        raise RuntimeError(f"提交失败 {j.get('error_code')}: {j.get('error_msg')}")
    tid = (j.get("result") or {}).get("task_id")
    if not tid:
        raise RuntimeError(f"提交响应无 task_id：{j}")
    return tid


def query(token, task_id):
    return _post(QUERY_URL, token, {"task_id": task_id})


def download(url, dest):
    r = requests.get(url, verify=VERIFY, timeout=120)
    r.raise_for_status()
    with open(dest, "wb") as f:
        f.write(r.content)
    return len(r.content)


def parse_result(j):
    """Extract markdown url / text from a query response if already finished."""
    res = j.get("result") or {}
    status = res.get("status")
    md_url = res.get("markdown_url") or res.get("md_url")
    return res, status, md_url


def process_image(image, token, out_dir, poll_sec=5, timeout_sec=1800):
    stem = os.path.splitext(os.path.basename(image))[0]
    md_path = os.path.join(out_dir, stem + ".md")
    json_path = os.path.join(out_dir, stem + ".json")
    meta_path = os.path.join(out_dir, stem + ".meta")
    if os.path.exists(md_path) and os.path.getsize(md_path) > 0:
        return "skip"
    with open(meta_path, "w", encoding="utf-8") as f:
        f.write("submitting\n")
    tid = submit(token, image)
    with open(meta_path, "w", encoding="utf-8") as f:
        f.write(tid + "\n")
    t0 = time.time()
    while True:
        if time.time() - t0 > timeout_sec:
            raise TimeoutError(f"任务超时 task_id={tid}")
        j = query(token, tid)
        if j.get("error_code"):
            raise RuntimeError(f"查询失败 {j.get('error_code')}: {j.get('error_msg')}")
        res, status, md_url = parse_result(j)
        if status == "success":
            text = None
            if md_url:
                r = requests.get(md_url, verify=VERIFY, timeout=120)
                r.raise_for_status()
                text = r.content.decode("utf-8", "replace")
            if text is None:
                text = json.dumps(res, ensure_ascii=False)
            with open(md_path, "w", encoding="utf-8") as f:
                f.write(text)
            with open(json_path, "w", encoding="utf-8") as f:
                json.dump(j, f, ensure_ascii=False, indent=2)
            return "ok"
        if status == "failed":
            with open(json_path, "w", encoding="utf-8") as f:
                json.dump(j, f, ensure_ascii=False, indent=2)
            raise RuntimeError(f"任务失败：{res.get('error_msg') or j}")
        time.sleep(poll_sec)


def scan_images(paths):
    imgs = []
    for p in paths:
        if os.path.isdir(p):
            for name in sorted(os.listdir(p)):
                if name.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff")):
                    imgs.append(os.path.join(p, name))
        elif os.path.isfile(p):
            imgs.append(p)
        else:
            print(f"[warn] 不存在：{p}", file=sys.stderr)
    return imgs


def main():
    ap = argparse.ArgumentParser(description="Baidu PaddleOCR-VL batch OCR")
    ap.add_argument("images", nargs="*", help="图片文件或目录")
    ap.add_argument("--out", default=os.path.join("out", "ocr"), help="输出目录")
    ap.add_argument("--resume", action="store_true", help="跳过已有 .md 的图片")
    ap.add_argument("--poll", type=int, default=5, help="轮询间隔秒")
    ap.add_argument("--timeout", type=int, default=1800, help="单图超时秒")
    ap.add_argument("--api-key", default=None)
    ap.add_argument("--secret-key", default=None)
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    if args.resume and not args.images:
        src_dir = os.path.join("素材")
        args.images = [src_dir] if os.path.isdir(src_dir) else []
        if not args.images:
            ap.error("--resume 需要图片目录（默认 素材/）")
    images = scan_images(args.images)
    if not images:
        ap.error("没有找到图片")
    api_key, secret_key = load_keys(args.api_key, args.secret_key)
    token = get_token(api_key, secret_key)

    manifest_path = os.path.join(args.out, "manifest.json")
    manifest = {}
    if os.path.exists(manifest_path):
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                manifest = json.load(f)
        except Exception:
            manifest = {}

    ok = skip = fail = 0
    for i, img in enumerate(images, 1):
        stem = os.path.splitext(os.path.basename(img))[0]
        print(f"[{i}/{len(images)}] {stem}", flush=True)
        try:
            result = process_image(img, token, args.out, args.poll, args.timeout)
            if result == "skip":
                skip += 1
                print("  skip", flush=True)
            else:
                ok += 1
                print("  ok", flush=True)
            manifest[stem] = {
                "file": os.path.basename(img),
                "sha256": sha256_file(img),
                "md": os.path.join(args.out, stem + ".md"),
                "status": "success",
            }
        except Exception as e:
            fail += 1
            print(f"  FAIL: {e}", flush=True)
            manifest[stem] = {
                "file": os.path.basename(img),
                "sha256": sha256_file(img),
                "status": "failed",
                "error": str(e),
            }
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)
    print(f"完成：成功 {ok}，跳过 {skip}，失败 {fail}")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
