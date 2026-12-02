"""验证非阻塞预检：上传后立刻问 preflight 应立即返回 pending，而不是等整本 PDF。"""

import json
import pathlib
import sys
import time
import urllib.request

import pymupdf

BASE = sys.argv[1]
TOKEN = sys.argv[2]
WORK = pathlib.Path(sys.argv[3])
WORK.mkdir(parents=True, exist_ok=True)
HEAD = {"X-FormatKit-Token": TOKEN}


def request(path, data=None, headers=None, raw=False):
    h = dict(HEAD)
    if headers:
        h.update(headers)
    req = urllib.request.Request(BASE + path, data=data, headers=h)
    with urllib.request.urlopen(req, timeout=300) as response:
        payload = response.read()
        return payload if raw else json.loads(payload.decode("utf-8"))


def upload(name, payload):
    boundary = "----fkpre"
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="files"; filename="{name}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode() + payload + f"\r\n--{boundary}--\r\n".encode()
    return request("/api/upload", data=body,
                   headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})["files"][0]


pdf = WORK / "big500.pdf"
if not pdf.exists():
    doc = pymupdf.open()
    for index in range(500):
        page = doc.new_page()
        for line in range(10):
            page.insert_text((56, 80 + line * 20), f"{index}-{line} 预检测试 English text", fontsize=10)
    doc.save(pdf)
    doc.close()
print(f"fixture {pdf.stat().st_size/1024/1024:.1f} MB, 500 页")

item = upload("big500.pdf", pdf.read_bytes())
started = time.monotonic()
pre = request("/api/preflight", data=json.dumps({"file_id": item["id"], "target": "txt"}).encode(),
              headers={"Content-Type": "application/json"})
latency = time.monotonic() - started
print(f"first preflight: {latency*1000:.0f} ms, pending={pre.get('pending')}")

poll_started = time.monotonic()
while pre.get("pending"):
    time.sleep(0.2)
    pre = request("/api/preflight", data=json.dumps({"file_id": item["id"], "target": "txt"}).encode(),
                  headers={"Content-Type": "application/json"})
print(f"ready after {time.monotonic()-poll_started:.1f}s, pages={pre['details'].get('pages')}, "
      f"characters={pre['details'].get('characters')}, can_convert={pre['can_convert']}")