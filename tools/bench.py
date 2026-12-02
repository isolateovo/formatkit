"""测一次真实耗时的基准：50 页混合 PDF → Word / Markdown / Excel。

只跑单进程 pdf2docx；多进程在 Windows/spawn 下实测会重复执行入口，
仅作为显式试验项保留（python tools/bench.py --multi）。
"""

import argparse
import pathlib
import tempfile
import time


def make_fixture(work: pathlib.Path) -> pathlib.Path:
    import pymupdf

    pdf_path = work / "bench.pdf"
    doc = pymupdf.open()
    for index in range(50):
        page = doc.new_page()
        page.insert_text((56, 70), f"第 {index + 1} 页 · FormatKit 基准测试", fontsize=16)
        y = 100
        for line in range(18):
            page.insert_text(
                (56, y),
                f"{index + 1}-{line}: 这是一段用于测试转换速度的中文正文，"
                f"包含 English words 与数字 {line * 7}。",
                fontsize=9,
            )
            y += 14
        for row in range(4):
            for col in range(3):
                rect = pymupdf.Rect(
                    56 + col * 150, y + row * 18,
                    56 + (col + 1) * 150, y + (row + 1) * 18,
                )
                page.draw_rect(rect, color=(0.4, 0.4, 0.4), width=0.5)
                page.insert_text((rect.x0 + 4, rect.y0 + 12), f"R{row}C{col}", fontsize=8)
    doc.save(pdf_path)
    doc.close()
    return pdf_path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--multi", action="store_true", help="显式试验 pdf2docx 多进程")
    args = parser.parse_args()

    work = pathlib.Path(tempfile.mkdtemp(prefix="fk-bench-"))
    pdf_path = make_fixture(work)
    print(f"fixture: {pdf_path.name} ({pdf_path.stat().st_size/1024:.0f} KB, 50 页)")

    from pdf2docx import Converter

    runs = [("pdf2docx 单进程", {})]
    if args.multi:
        runs.append(("pdf2docx 多进程（试验）", {"multi_processing": True, "cpu_count": 4}))
    for label, kwargs in runs:
        out = work / f"{label}.docx"
        started = time.monotonic()
        converter = Converter(str(pdf_path))
        try:
            converter.convert(str(out), **kwargs)
        finally:
            converter.close()
        print(f"{label}: {time.monotonic() - started:.1f}s, {out.stat().st_size/1024:.0f} KB")

    from pymupdf4llm.helpers.pymupdf_rag import to_markdown

    document = __import__("pymupdf").open(pdf_path)
    started = time.monotonic()
    to_markdown(document, write_images=False, page_separators=True)
    document.close()
    print(f"pymupdf4llm: {time.monotonic() - started:.1f}s")


if __name__ == "__main__":
    main()
