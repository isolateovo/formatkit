"""按 Trae 报告复测：Markdown 图片包、EXIF/多帧、上传删除。"""

import io
import json
import pathlib
import sys
import time
import urllib.error
import urllib.request
import zipfile

import pymupdf
from PIL import Image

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
    boundary = "----fktrae"
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="files"; filename="{name}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode() + payload + f"\r\n--{boundary}--\r\n".encode()
    return request("/api/upload", data=body,
                   headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})["files"][0]


def convert(item, target, wait=300):
    pre = request("/api/preflight", data=json.dumps({"file_id": item["id"], "target": target}).encode(),
                  headers={"Content-Type": "application/json"})
    while pre.get("pending"):
        time.sleep(0.1)
        pre = request("/api/preflight", data=json.dumps({"file_id": item["id"], "target": target}).encode(),
                      headers={"Content-Type": "application/json"})
    if not pre["can_convert"]:
        raise RuntimeError(pre["warnings"])
    job_id = request("/api/jobs", data=json.dumps({"file_ids": [item["id"]], "target": target}).encode(),
                     headers={"Content-Type": "application/json"})["job_ids"][0]
    job = None
    for _ in range(wait * 10):
        job = next((j for j in request("/api/jobs")["jobs"] if j["id"] == job_id), None)
        if job and job["status"] in {"done", "failed", "skipped", "cancelled"}:
            break
        time.sleep(0.1)
    return job, request(f"/api/download/{job_id}?token={TOKEN}", raw=True)


# 1. 带图 PDF -> Markdown，下载 zip
png = WORK / "pic.png"
Image.new("RGB", (120, 80), "orange").save(png)
pdf = WORK / "illustrated.pdf"
doc = pymupdf.open()
page = doc.new_page()
page.insert_text((72, 80), "带图文档", fontsize=16)
for index in range(6):
    page.insert_text(
        (72, 340 + index * 16),
        f"第 {index + 1} 段正文：用于让预检确认这是文字版 PDF，中文 English 123。",
        fontsize=10,
    )
page.insert_image(pymupdf.Rect(72, 110, 300, 300), filename=str(png))
doc.save(pdf)
doc.close()
job, payload = convert(upload("illustrated.pdf", pdf.read_bytes()), "md")
print("md job:", job["status"], "has_media:", job["has_media"], "bytes:", len(payload))
with zipfile.ZipFile(io.BytesIO(payload)) as archive:
    names = archive.namelist()
    text = archive.read(job["output_name"]).decode("utf-8")
print("zip 条目:", names[:4], "…", len(names))
assert any(item.endswith(".png") for item in names), "zip 里没有图片"
assert "C:/" not in text and "C:\\" not in text, "Markdown 里仍有绝对路径"
print("图片引用示例:", [line for line in text.splitlines() if "![" in line][:1])

# 2. 多帧 TIFF -> PDF
tiff = WORK / "frames.tiff"
first = Image.new("RGB", (80, 80), "blue")
second = Image.new("RGB", (80, 80), "green")
first.save(tiff, save_all=True, append_images=[second])
job, payload = convert(upload("frames.tiff", tiff.read_bytes()), "pdf")
doc = pymupdf.open(stream=payload, filetype="pdf")
pages = doc.page_count
doc.close()
print("tiff pages:", pages, "warnings:", [w for w in job["report"]["warnings"] if "多帧" in w])
assert pages == 2, "多帧图片丢帧"

# 3. EXIF 方向
rotated = WORK / "rotated.jpg"
image = Image.new("RGB", (160, 60), "red")
exif = image.getexif()
exif[0x0112] = 6
image.save(rotated, exif=exif)
job, payload = convert(upload("rotated.jpg", rotated.read_bytes()), "pdf")
doc = pymupdf.open(stream=payload, filetype="pdf")
rect = doc[0].rect
doc.close()
print(f"rotated page: {rect.width:.0f}x{rect.height:.0f}")
assert rect.height > rect.width, "EXIF 方向未应用"

# 4. 删除上传副本
item = upload("temp.md", b"# temp\n\nhello\n")
deleted = request("/api/uploads/delete", data=json.dumps({"id": item["id"]}).encode(),
                  headers={"Content-Type": "application/json"})
print("delete upload:", deleted)
try:
    request("/api/preflight", data=json.dumps({"file_id": item["id"], "target": "html"}).encode(),
            headers={"Content-Type": "application/json"})
    raise AssertionError("删除后仍能预检")
except urllib.error.HTTPError as exc:
    print("preflight after delete:", exc.code)

print("OK")