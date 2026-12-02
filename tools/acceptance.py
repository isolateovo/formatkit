"""发布包收尾验收：公式注入、快捷方式、中文 PDF 文本层、50 页耗时。"""

import io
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


def upload(path):
    boundary = "----fkcheck"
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
        raise RuntimeError(f"预检失败：{pre['warnings']}")
    started = time.monotonic()
    job_id = request("/api/jobs", data=json.dumps({"file_ids": [item["id"]], "target": target}).encode(),
                     headers={"Content-Type": "application/json"})["job_ids"][0]
    job = None
    for _ in range(6000):
        job = next((j for j in request("/api/jobs")["jobs"] if j["id"] == job_id), None)
        if job and job["status"] in {"done", "failed", "skipped"}:
            break
        time.sleep(0.05)
    elapsed = time.monotonic() - started
    if job["status"] != "done":
        raise RuntimeError(job.get("error"))
    return job, request(f"/api/download/{job_id}?token={TOKEN}", raw=True), elapsed


# 1. Excel 公式注入
pdf = WORK / "inject.pdf"
doc = pymupdf.open()
page = doc.new_page()
page.insert_text((72, 80), "这是一份用于验证公式注入的表格文本，包含足够的正文。", fontsize=12)
page.insert_text((72, 110), "=1+1", fontsize=12)
page.insert_text((72, 140), "@cmd", fontsize=12)
page.insert_text((72, 170), "更多正文 English 123，确保预检不会误判为扫描件。", fontsize=12)
doc.save(pdf)
doc.close()
job, payload, _ = convert(upload(pdf), "xlsx")
from openpyxl import load_workbook

workbook = load_workbook(io.BytesIO(payload))
cells = [c for row in workbook.active.iter_rows() for c in row if c.value]
print("Excel 注入：", [(c.value, c.data_type) for c in cells])
assert all(c.data_type != "f" for c in cells), "仍被写成公式"

# 2. 快捷方式（OneDrive 兼容路径）——不覆盖用户已有的桌面快捷方式
desktop_lnk = pathlib.Path.home() / "Desktop" / "FormatKit.lnk"
if desktop_lnk.is_file():
    print("快捷方式：已存在同名快捷方式，跳过以免覆盖")
else:
    result = request("/api/shortcut", data=b"{}", headers={"Content-Type": "application/json"})
    print("快捷方式：", result)
    lnk = pathlib.Path(result.get("path", ""))
    if lnk.is_file():
        lnk.unlink()

# 3. 中文 PDF 文本层 + 字体子集体积
md = WORK / "cn.md"
md.write_text("# 中文标题\n\n正文 English 123。\n\n- 项目一\n", encoding="utf-8")
job, payload, _ = convert(upload(md), "pdf")
doc = pymupdf.open(stream=payload, filetype="pdf")
text = doc[0].get_text()
fonts = [f[3] for f in doc[0].get_fonts()]
doc.close()
print(f"md→pdf：{len(payload)} 字节，字体={fonts}，文本={text.strip()[:20]!r}")
assert "中文标题" in text, "中文文本层丢失"
assert len(payload) < 2_000_000, "字体没有做子集"

# 4. 50 页耗时
big = WORK / "big50.pdf"
doc = pymupdf.open()
for index in range(50):
    page = doc.new_page()
    page.insert_text((56, 70), f"第 {index + 1} 页", fontsize=16)
    y = 100
    for line in range(18):
        page.insert_text((56, y), f"{index}-{line}: 中文正文 English {line}。", fontsize=9)
        y += 14
doc.save(big)
doc.close()
item = upload(big)
for target in ("txt", "xlsx", "md", "docx"):
    job, payload, elapsed = convert(item, target)
    print(f"50 页 PDF→{target:<4}: {elapsed:.1f}s  ({job['engine']})")