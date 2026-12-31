#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tiny LAN upload server for phone photos / recordings (no third-party deps).

Usage:
    python lan_upload.py --port 8765 --dest 素材
Then open http://<your-lan-ip>:8765 on the phone (same Wi-Fi) and pick files.
"""
import argparse
import json
import os
import re
import socket
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>手机 → 电脑 上传</title>
<style>
body{font-family:system-ui,sans-serif;margin:0;padding:24px;background:#f5f6f8;color:#222}
h1{font-size:20px;margin:0 0 16px}
.box{background:#fff;border-radius:12px;padding:16px;box-shadow:0 1px 4px rgba(0,0,0,.08)}
input[type=file]{width:100%;margin:8px 0 16px}
button{width:100%;padding:12px;font-size:16px;border:0;border-radius:8px;background:#2563eb;color:#fff}
#log{margin-top:16px;white-space:pre-wrap;font-size:13px;color:#444}
</style></head><body>
<h1>选择照片 / 录音上传到电脑</h1>
<div class="box">
<input id="f" type="file" multiple accept="image/*,audio/*,.mp3,.wav,.m4a">
<button onclick="up()">开始上传</button>
<div id="log"></div>
</div>
<script>
async function up(){
  const fs=document.getElementById('f').files, log=document.getElementById('log');
  if(!fs.length){log.textContent='没有选择文件';return}
  let ok=0;
  for(const f of fs){
    log.textContent+=`上传 ${f.name} (${(f.size/1048576).toFixed(1)} MB)...\\n`;
    const fd=new FormData(); fd.append('file', f, f.name);
    try{const r=await fetch('/upload',{method:'POST',body:fd}); const j=await r.json();
      if(j.ok){ok++; log.textContent+=`  成功\\n`}else{log.textContent+=`  失败 ${j.error}\\n`}}
    catch(e){log.textContent+=`  失败 ${e}\\n`}
  }
  log.textContent+=`完成：${ok}/${fs.length}\\n`;
}
</script></body></html>"""


def make_handler(dest_dir):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send(self, code, body, ctype):
            if isinstance(body, str):
                body = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                self._send(200, PAGE, "text/html; charset=utf-8")
            elif self.path == "/list":
                items = sorted(os.listdir(dest_dir)) if os.path.isdir(dest_dir) else []
                self._send(200, json.dumps(items, ensure_ascii=False), "application/json; charset=utf-8")
            else:
                self._send(404, "not found", "text/plain")

        def do_POST(self):
            if self.path != "/upload":
                self._send(404, "not found", "text/plain")
                return
            try:
                ctype = self.headers.get("Content-Type", "")
                m = re.search(r"boundary=\"?([^\";]+)\"?", ctype)
                if not m:
                    self._send(400, json.dumps({"ok": False, "error": "no boundary"}), "application/json")
                    return
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
                boundary = m.group(1).encode()
                saved = []
                for fn, data in parse_multipart(body, boundary):
                    name = os.path.basename(fn) or "upload.bin"
                    if os.path.exists(os.path.join(dest_dir, name)):
                        base, ext = os.path.splitext(name)
                        k = 1
                        while os.path.exists(os.path.join(dest_dir, f"{base}_{k}{ext}")):
                            k += 1
                        name = f"{base}_{k}{ext}"
                    with open(os.path.join(dest_dir, name), "wb") as f:
                        f.write(data)
                    saved.append(name)
                if not saved:
                    self._send(400, json.dumps({"ok": False, "error": "no file"}),
                               "application/json; charset=utf-8")
                    return
                self._send(200, json.dumps({"ok": True, "saved": saved}, ensure_ascii=False),
                           "application/json; charset=utf-8")
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}),
                           "application/json; charset=utf-8")

    return Handler


def parse_multipart(body, boundary):
    out = []
    delim = b"--" + boundary
    for part in body.split(delim)[1:]:
        if part.startswith(b"--"):
            break
        part = part.lstrip(b"\r\n")
        if b"\r\n\r\n" not in part:
            continue
        head, data = part.split(b"\r\n\r\n", 1)
        if data.endswith(b"\r\n"):
            data = data[:-2]
        headers = head.decode("utf-8", "replace")
        m = re.search(r'filename="([^"]*)"', headers)
        if m:
            out.append((m.group(1), data))
    return out


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def main():
    ap = argparse.ArgumentParser(description="LAN upload server")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--dest", default="素材")
    args = ap.parse_args()
    os.makedirs(args.dest, exist_ok=True)
    srv = ThreadingHTTPServer((args.host, args.port), make_handler(args.dest))
    print(f"手机打开：http://{lan_ip()}:{args.port}  （保存到 {os.path.abspath(args.dest)}）",
          flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    sys.exit(main())
