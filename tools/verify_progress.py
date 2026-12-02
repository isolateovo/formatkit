"""验证发布包里 PDF→Word 的进度是真实推进的。"""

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


def request(path, data=None, headers=None):
    h = dict(HEAD)
    if headers:
        h.update(headers)
    req = urllib.request.Request(BASE + path, data=data, headers=h)
    with urllib.request.urlopen(req, timeout=300) as response:
        return json.loads(response.read().decode("utf-8"))


pdf = WORK / "progress.pdf"
if not pdf.exists():
    doc = pymupdf.open()
    for index in range(120):
        page = doc.new_page()
        for line in range(14):
            page.insert_text((56, 80 + line * 16), f"{index}-{line} 进度验证 English text", fontsize=10)
    doc.save(pdf)
    doc.close()

boundary = "----fkprogress"
body = (
    f"--{boundary}\r\n"
    'Content-Disposition: form-data; name="files"; filename="big.pdf"\r\n'
    "Content-Type: application/octet-stream\r\n\r\n"
).encode() + pdf.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
item = request("/api/upload", data=body,
               headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})["files"][0]

job_id = request("/api/jobs", data=json.dumps({"file_ids": [item["id"]], "target": "docx"}).encode(),
                 headers={"Content-Type": "application/json"})["job_ids"][0]
values = set()
job = None
for _ in range(6000):
    job = next((j for j in request("/api/jobs")["jobs"] if j["id"] == job_id), None)
    if job:
        values.add(int(job["progress"]))
    if job and job["status"] in {"done", "failed", "cancelled"}:
        break
    time.sleep(0.05)
print(f"status={job['status']} engine={job['engine']} progress_samples={len(values)} values={sorted(values)}")
assert job["status"] == "done", job
assert len(values) >= 4, "进度没有真实推进"
print("OK")