"""打包前依赖自检：缺任何一个，PyInstaller 都会静默打出残缺包。"""

import importlib
import sys


try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

REQUIRED = [
    ("pymupdf", "PyMuPDF"),
    ("pymupdf4llm", "pymupdf4llm"),
    ("pdf2docx", "pdf2docx"),
    ("openpyxl", "openpyxl"),
    ("docx", "python-docx"),
    ("PIL", "Pillow"),
    ("fontTools", "fonttools"),
    ("mammoth", "mammoth"),
    ("markdownify", "markdownify"),
    ("markdown", "markdown"),
    ("bs4", "beautifulsoup4"),
]

missing = []
for module, package in REQUIRED:
    try:
        importlib.import_module(module)
    except Exception:
        missing.append(package)

if missing:
    print("缺少打包依赖：" + "、".join(missing), file=sys.stderr)
    print("请执行：python -m pip install -r requirements.txt", file=sys.stderr)
    raise SystemExit(1)

print(f"依赖自检通过（{len(REQUIRED)} 个运行时库）")