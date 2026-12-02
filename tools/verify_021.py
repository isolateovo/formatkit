"""验证 0.2.1 新增：multipart 上传、后台导入引擎包、取消任务。"""

import io
import json
import pathlib
import sys
import time
import urllib.request
import zipfile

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


def multipart(field, filename, payload):
    boundary = "----fkverify"
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode() + payload + f"\r\n--{boundary}--\r\n".encode()
    return body, {"Content-Type": f"multipart/form-data; boundary={boundary}"}


def upload_bytes(name, payload):
    body, headers = multipart("files", name, payload)
    return request("/api/upload", data=body, headers=headers)["files"][0]


# 1. multipart 上传（含中文文件名）
md = "# 上传测试\n\n中文正文 English 123。\n".encode("utf-8")
item = upload_bytes("中文 名称.md", md)
print("1) 上传：", item["name"], item["size"], "bytes")

# 2. 后台导入引擎包：响应应立即返回
fake = io.BytesIO()
with zipfile.ZipFile(fake, "w") as z:
    z.writestr("Pandoc/pandoc.exe", pathlib.Path(r"C:\Windows\System32\where.exe").read_bytes())
body, headers = multipart("archive", "engines-pandoc-win64.zip", fake.getvalue())
started = time.monotonic()
result = request("/api/packs/import", data=body, headers=headers)
elapsed = time.monotonic() - started
print(f"2) 导入响应：{elapsed:.2f}s {result}")

deadline = time.time() + 30
state = None
while time.time() < deadline:
    jobs = request("/api/packs/progress")["jobs"]
    state = jobs.get("__import__")
    if state and state["status"] in {"done", "failed"}:
        break
    time.sleep(0.2)
print("   导入状态：", state["status"], state["message"])

# 3. 取消：150 页 PDF → Word，开始后 1 秒取消
big = WORK / "big150.pdf"
doc = pymupdf.open()
for index in range(150):
    page = doc.new_page()
    page.insert_text((56, 70), f"第 {index + 1} 页", fontsize=14)
    y = 100
    for line in range(16):
        page.insert_text((56, y), f"{index}-{line}: 取消测试正文 English {line}。", fontsize=9)
        y += 13
doc.save(big)
doc.close()
item = upload_bytes("big150.pdf", big.read_bytes())
job_id = request("/api/jobs", data=json.dumps({"file_ids": [item["id"]], "target": "docx"}).encode(),
                 headers={"Content-Type": "application/json"})["job_ids"][0]
time.sleep(1.0)
cancel = request("/api/jobs/cancel", data=json.dumps({"id": job_id}).encode(),
                 headers={"Content-Type": "application/json"})
print("3) 取消请求：", cancel)
job = None
for _ in range(2400):
    job = next((j for j in request("/api/jobs")["jobs"] if j["id"] == job_id), None)
    if job and job["status"] in {"done", "failed", "cancelled", "skipped"}:
        break
    time.sleep(0.1)
print(f"   最终状态：{job['status']}，产物名={job['output_name']!r}")
assert job["status"] == "cancelled", job
assert not job["output_name"], "取消后不应留下产物"

# 4. 取消后的引擎状态
packs = request("/api/packs")["packs"]
pandoc = next(p for p in packs if p["id"] == "pandoc")
print("4) pandoc installed =", pandoc["installed"], "bundled =", pandoc["bundled"])
print("OK")