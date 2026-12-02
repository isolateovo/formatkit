"""打包版实测：50 页 PDF 的转换耗时（用户视角：点开始到出结果）。"""

import json
import pathlib
import sys
import time
import urllib.request

import pymupdf

BASE = sys.argv[1]
TOKEN = sys.argv[2]
HEAD = {"X-FormatKit-Token": TOKEN}
work = pathlib.Path(sys.argv[3])
work.mkdir(parents=True, exist_ok=True)


def request(path, data=None, headers=None, raw=False):
    h = dict(HEAD)
    if headers:
        h.update(headers)
    req = urllib.request.Request(BASE + path, data=data, headers=h)
    with urllib.request.urlopen(req, timeout=300) as response:
        payload = response.read()
        return payload if raw else json.loads(payload.decode("utf-8"))


def upload(path):
    boundary = "----fkbench"
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="files"; filename="{path.name}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode() + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    return request("/api/upload", data=body,
                   headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})["files"][0]


def convert(item, target):
    pre = request("/api/preflight", data=json.dumps({"file_id": item["id"], "target": target}).encode(),
                  headers={"Content-Type": "application/json"})
    if not pre["can_convert"]:
        return f"SKIP {pre['warnings']}", None
    started = time.monotonic()
    job_id = request("/api/jobs", data=json.dumps({"file_ids": [item["id"]], "target": target}).encode(),
                     headers={"Content-Type": "application/json"})["job_ids"][0]
    job = None
    for _ in range(3000):
        job = next((j for j in request("/api/jobs")["jobs"] if j["id"] == job_id), None)
        if job and job["status"] in {"done", "failed", "skipped"}:
            break
        time.sleep(0.05)
    elapsed = time.monotonic() - started
    if job["status"] != "done":
        return f"FAIL {job['error']}", elapsed
    return f"OK engine={job['engine']}", elapsed


pdf = work / "bench50.pdf"
if not pdf.exists():
    doc = pymupdf.open()
    for index in range(50):
        page = doc.new_page()
        page.insert_text((56, 70), f"第 {index + 1} 页 · 基准", fontsize=16)
        y = 100
        for line in range(18):
            page.insert_text((56, y), f"{index}-{line}: 中文正文 English {line * 3}，用于测量转换耗时。", fontsize=9)
            y += 14
    doc.save(pdf)
    doc.close()

item = upload(pdf)
print(f"50 页 PDF（{pdf.stat().st_size / 1024:.0f} KB）")
for target in ("md", "xlsx", "txt", "docx"):
    result, elapsed = convert(item, target)
    print(f"  PDF→{target:<4}: {result}  {elapsed:.1f}s" if elapsed is not None else f"  PDF→{target}: {result}")