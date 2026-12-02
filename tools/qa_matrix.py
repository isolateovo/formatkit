"""QA 矩阵：把每个支持的方向真跑一遍，并校验产物能被对应程序打开。"""

from __future__ import annotations

import json
import pathlib
import sys


try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
import time
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8793"
TOKEN = sys.argv[2] if len(sys.argv) > 2 else "testtok"
HEAD = {"X-FormatKit-Token": TOKEN}
WORK = pathlib.Path(sys.argv[3]) if len(sys.argv) > 3 else pathlib.Path(".")

failures: list[str] = []
checks = 0


def request(path, data=None, headers=None, raw=False):
    h = dict(HEAD)
    if headers:
        h.update(headers)
    req = urllib.request.Request(BASE + path, data=data, headers=h)
    with urllib.request.urlopen(req, timeout=180) as response:
        payload = response.read()
        return payload if raw else json.loads(payload.decode("utf-8"))


def upload(path: pathlib.Path):
    boundary = "----formatkitqa"
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="files"; filename="{path.name}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode() + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    return request(
        "/api/upload",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )["files"][0]


def run(source: pathlib.Path, target: str):
    item = upload(source)
    pre = request(
        "/api/preflight",
        data=json.dumps({"file_id": item["id"], "target": target}).encode(),
        headers={"Content-Type": "application/json"},
    )
    # 预检现在是非阻塞的：PDF 还在后台分析时会返回 pending，轮询到出结果为止
    deadline = time.time() + 120
    while pre.get("pending") and time.time() < deadline:
        time.sleep(0.1)
        pre = request(
            "/api/preflight",
            data=json.dumps({"file_id": item["id"], "target": target}).encode(),
            headers={"Content-Type": "application/json"},
        )
    if not pre["can_convert"]:
        return pre, None
    jobs = request(
        "/api/jobs",
        data=json.dumps({"file_ids": [item["id"]], "target": target}).encode(),
        headers={"Content-Type": "application/json"},
    )
    job_id = jobs["job_ids"][0]
    job = None
    for _ in range(900):
        job = next((j for j in request("/api/jobs")["jobs"] if j["id"] == job_id), None)
        if job and job["status"] in {"done", "failed", "skipped"}:
            break
        time.sleep(0.2)
    return pre, job


def save(job_id: str) -> bytes:
    return request(f"/api/download/{job_id}?token={TOKEN}", raw=True)


def check(label: str, condition: bool, detail: str = "") -> None:
    global checks
    checks += 1
    if condition:
        print(f"  PASS  {label}")
    else:
        print(f"  FAIL  {label} {detail}")
        failures.append(f"{label} {detail}")


def validate(target: str, payload: bytes, label: str) -> None:
    import io

    if target == "pdf":
        import pymupdf

        doc = pymupdf.open(stream=payload, filetype="pdf")
        text = "".join(page.get_text() for page in doc)
        pages = doc.page_count
        doc.close()
        expects_text = "图片" not in label and "png" not in label.lower()
        ok = pages >= 1 and len(payload) > 1500 and (bool(text.strip()) if expects_text else True)
        check(f"{label}: PDF 可打开 / {pages} 页 / {len(text)} 字", ok, payload[:40].hex())
    elif target == "docx":
        import io as _io

        from docx import Document

        document = Document(_io.BytesIO(payload))
        paragraphs = [p.text for p in document.paragraphs if p.text.strip()]
        check(f"{label}: DOCX 可打开 / {len(paragraphs)} 段", len(paragraphs) >= 1)
    elif target == "xlsx":
        import io as _io

        from openpyxl import load_workbook

        workbook = load_workbook(_io.BytesIO(payload))
        values = [
            cell.value for sheet in workbook.worksheets for row in sheet.iter_rows() for cell in row if cell.value
        ]
        workbook.close()
        check(f"{label}: XLSX 可打开 / {len(values)} 个非空单元格", len(values) >= 1)
    elif target == "md":
        text = payload.decode("utf-8", errors="replace")
        check(f"{label}: Markdown 非空（{len(text)} 字）", len(text) > 5)
    elif target == "txt":
        text = payload.decode("utf-8", errors="replace")
        check(f"{label}: TXT 非空（{len(text)} 字）", len(text) > 5)
    elif target == "html":
        text = payload.decode("utf-8", errors="replace").lower()
        check(f"{label}: HTML 含标签", "<html" in text or "<h1" in text or "<p" in text)


fixtures = WORK / "fixtures"
fixtures.mkdir(parents=True, exist_ok=True)

md = fixtures / "中文 名称 测试.md"
md.write_text("# 中文标题\n\n正文 English 123。\n\n| 列 | 值 |\n|---|---|\n| A | 1 |\n", encoding="utf-8")

txt = fixtures / "notes.txt"
txt.write_text("第一段中文\n\nSecond paragraph English.", encoding="utf-8")

html = fixtures / "page.html"
html.write_text(
    "<html><body><h1>网页标题</h1><p>正文 <b>加粗</b> English。</p><ul><li>项一</li></ul></body></html>",
    encoding="utf-8",
)

docx_path = fixtures / "sample.docx"
if not docx_path.exists():
    from docx import Document

    d = Document()
    d.add_heading("打包测试文档", 1)
    d.add_paragraph("这一份用来验证 Word 转 PDF 与 PDF 转 Word。")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text = "格式"
    t.cell(0, 1).text = "说明"
    t.cell(1, 0).text = "PDF"
    t.cell(1, 1).text = "版面固定"
    d.save(docx_path)

png = fixtures / "图片 测试.png"
if not png.exists():
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (800, 500), "#eef6f3")
    ImageDraw.Draw(img).text((60, 220), "FORMATKIT QA", fill="#087f72")
    img.save(png)

pdf_path = fixtures / "text.pdf"
if not pdf_path.exists():
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 90), "FormatKit QA PDF", fontsize=18)
    page.insert_text((72, 130), "Readable text for conversion.", fontsize=11)
    doc.save(pdf_path)
    doc.close()

scanned = fixtures / "scanned.pdf"
if not scanned.exists():
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(page.rect, filename=str(png))
    doc.save(scanned)
    doc.close()

matrix = [
    (md, "pdf"), (md, "html"), (md, "docx"),
    (txt, "pdf"), (txt, "html"), (txt, "docx"), (txt, "md"),
    (html, "pdf"), (html, "md"), (html, "docx"),
    (docx_path, "pdf"), (docx_path, "md"), (docx_path, "html"),
    (png, "pdf"),
    (pdf_path, "docx"), (pdf_path, "xlsx"), (pdf_path, "md"), (pdf_path, "txt"),
]

print(f"目标服务：{BASE}")
for source, target in matrix:
    label = f"{source.name} -> {target}"
    print(label)
    pre, job = run(source, target)
    if job is None:
        check(f"{label}: 预检可转换", False, str(pre.get("warnings")))
        continue
    if job["status"] != "done":
        check(f"{label}: 转换成功", False, job.get("error", ""))
        continue
    payload = save(job["id"])
    validate(target, payload, label)
    check(f"{label}: 说明含引擎", bool(job.get("engine")), job.get("engine", ""))

# 扫描件必须被拦住
print("scanned.pdf -> docx（应当被拦截）")
pre, _ = run(scanned, "docx")
check("扫描件被预检拦截", pre["status"] == "scan_unsupported", pre.get("status", ""))

# 同格式应当跳过
print("sample.docx -> docx（应当跳过）")
pre, job = run(docx_path, "docx")
check("同格式标记 skip", pre["status"] == "skip", pre.get("status", ""))

# 重名不覆盖
print("同一文件转换两次（重名加序号）")
_, j1 = run(md, "pdf")
_, j2 = run(md, "pdf")
check("两次产物不同名", j1 and j2 and j1["output_name"] != j2["output_name"], f"{j1 and j1['output_name']} / {j2 and j2['output_name']}")

print()
print(f"共 {checks} 项检查，失败 {len(failures)} 项")
for item in failures:
    print(" -", item)
sys.exit(1 if failures else 0)