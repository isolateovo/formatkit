"""测一次真实耗时的基准：50 页混合 PDF → Word / Markdown / Excel。"""

import pathlib
import tempfile
import time

import pymupdf

work = pathlib.Path(tempfile.mkdtemp(prefix="fk-bench-"))
pdf_path = work / "bench.pdf"
doc = pymupdf.open()
for index in range(50):
    page = doc.new_page()
    page.insert_text((56, 70), f"第 {index + 1} 页 · FormatKit 基准测试", fontsize=16)
    y = 100
    for line in range(18):
        page.insert_text((56, y), f"{index + 1}-{line}: 这是一段用于测试转换速度的中文正文，包含 English words 与数字 {line * 7}。", fontsize=9)
        y += 14
    # 简易表格
    for row in range(4):
        for col in range(3):
            rect = pymupdf.Rect(56 + col * 150, y + row * 18, 56 + (col + 1) * 150, y + (row + 1) * 18)
            page.draw_rect(rect, color=(0.4, 0.4, 0.4), width=0.5)
            page.insert_text((rect.x0 + 4, rect.y0 + 12), f"R{row}C{col}", fontsize=8)
doc.save(pdf_path)
doc.close()
print(f"fixture: {pdf_path.name} ({pdf_path.stat().st_size/1024:.0f} KB, 50 页)")

from pdf2docx import Converter

for label, kwargs in [("pdf2docx 单进程", {}), ("pdf2docx 多进程", {"multi_processing": True, "cpu_count": 4})]:
    out = work / f"{label}.docx"
    started = time.monotonic()
    converter = Converter(str(pdf_path))
    try:
        converter.convert(str(out), **kwargs)
    finally:
        converter.close()
    print(f"{label}: {time.monotonic() - started:.1f}s, {out.stat().st_size/1024:.0f} KB")

from pymupdf4llm.helpers.pymupdf_rag import to_markdown

document = pymupdf.open(pdf_path)
started = time.monotonic()
md = to_markdown(document, write_images=False, page_separators=True)
document.close()
print(f"pdf→markdown: {time.monotonic() - started:.1f}s, {len(md)} chars")

started = time.monotonic()
document = pymupdf.open(pdf_path)
text = "".join(page.get_text() for page in document)
document.close()
print(f"pdf→text: {time.monotonic() - started:.1f}s, {len(text)} chars")

started = time.monotonic()
document = pymupdf.open(pdf_path)
tables = 0
for page in document:
    tables += len(page.find_tables().tables)
document.close()
print(f"pdf table scan: {time.monotonic() - started:.1f}s, {tables} tables")