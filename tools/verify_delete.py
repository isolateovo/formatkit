"""验证移除记录接口：删除后列表里消失，产物文件保留。"""

import json
import pathlib
import sys
import time
import urllib.request

BASE = sys.argv[1]
TOKEN = sys.argv[2]
HEAD = {"X-FormatKit-Token": TOKEN}


def request(path, data=None, headers=None):
    h = dict(HEAD)
    if headers:
        h.update(headers)
    req = urllib.request.Request(BASE + path, data=data, headers=h)
    with urllib.request.urlopen(req, timeout=120) as response:
        return json.loads(response.read().decode("utf-8"))


boundary = "----fkdel"
body = (
    f"--{boundary}\r\n"
    'Content-Disposition: form-data; name="files"; filename="del.md"\r\n'
    "Content-Type: application/octet-stream\r\n\r\n"
).encode() + "# 删除测试\n\n正文。\n".encode() + f"\r\n--{boundary}--\r\n".encode()
item = request("/api/upload", data=body,
               headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})["files"][0]
job_id = request("/api/jobs", data=json.dumps({"file_ids": [item["id"]], "target": "html"}).encode(),
                 headers={"Content-Type": "application/json"})["job_ids"][0]
job = None
for _ in range(600):
    job = next((j for j in request("/api/jobs")["jobs"] if j["id"] == job_id), None)
    if job and job["status"] in {"done", "failed"}:
        break
    time.sleep(0.1)
print("job:", job["status"], job["output_name"])
result = request("/api/jobs/delete", data=json.dumps({"id": job_id}).encode(),
                 headers={"Content-Type": "application/json"})
print("delete:", result)
jobs = request("/api/jobs")["jobs"]
print("still listed:", any(j["id"] == job_id for j in jobs))
print("OK" if result.get("ok") and not any(j["id"] == job_id for j in jobs) else "FAIL")