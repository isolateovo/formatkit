"""轻量转换层：不依赖 LibreOffice / Pandoc 也能完成主要转换。

三条技术路线：
1. Office/WPS 已安装时，用 COM 调用本机程序导出 PDF（保真最高、速度最快）；
2. DOCX 没有 Office 时，用 mammoth 把文档还原成 HTML，再由 PyMuPDF Story 排版成 PDF；
3. Markdown / HTML / TXT 与 DOCX 之间用纯 Python 库互转。

体积代价只有几 MB，换掉 900 MB 的外部引擎；需要极致保真时仍可安装引擎包。
"""

from __future__ import annotations

import base64
import io
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Callable

# 扩展名 -> [(COM ProgID, 显示名)]
COM_APPS: dict[str, tuple[tuple[str, str], ...]] = {
    ".docx": (("Word.Application", "Microsoft Word"), ("KWPS.Application", "WPS 文字")),
    ".doc": (("Word.Application", "Microsoft Word"), ("KWPS.Application", "WPS 文字")),
    ".rtf": (("Word.Application", "Microsoft Word"), ("KWPS.Application", "WPS 文字")),
    ".xlsx": (("Excel.Application", "Microsoft Excel"), ("KET.Application", "WPS 表格")),
    ".xls": (("Excel.Application", "Microsoft Excel"), ("KET.Application", "WPS 表格")),
    ".pptx": (("PowerPoint.Application", "Microsoft PowerPoint"), ("KWPP.Application", "WPS 演示")),
    ".ppt": (("PowerPoint.Application", "Microsoft PowerPoint"), ("KWPP.Application", "WPS 演示")),
}

# ODF 走不了 COM，只能靠 LibreOffice 引擎包。
ODF_EXTS = {".odt", ".ods", ".odp"}

_provider_cache: dict[str, str] = {}
_provider_lock = threading.Lock()

FONT_CANDIDATES = ("msyh.ttc", "msyhl.ttc", "simsun.ttc", "simhei.ttf", "simkai.ttf")

STORY_CSS = """
body { font-family: "Droid Sans Fallback", "Microsoft YaHei", sans-serif; font-size: 10.5pt; line-height: 1.55; color: #1a1a1a; }
h1 { font-size: 19pt; font-weight: bold; margin: 0 0 10pt; }
h2 { font-size: 15pt; font-weight: bold; margin: 14pt 0 8pt; }
h3 { font-size: 12.5pt; font-weight: bold; margin: 12pt 0 6pt; }
h4, h5, h6 { font-size: 11pt; font-weight: bold; margin: 10pt 0 5pt; }
p { margin: 0 0 7pt; }
ul, ol { margin: 0 0 8pt 16pt; }
li { margin: 0 0 4pt; }
table { border-collapse: collapse; margin: 6pt 0 10pt; width: 100%; }
th, td { border: 1px solid #9aa5a2; padding: 3pt 5pt; vertical-align: top; }
th { background: #eef4f2; font-weight: bold; }
code, pre { font-family: monospace; font-size: 9.5pt; }
pre { background: #f5f7f6; padding: 6pt; }
blockquote { margin: 6pt 0 8pt 10pt; color: #444; }
img { max-width: 100%; }
"""


# ---------------------------------------------------------------------------
# 本机 Office / WPS 探测（只查注册表，不启动程序）
# ---------------------------------------------------------------------------


def _progid_exists(progid: str) -> bool:
    if os.name != "nt":
        return False
    try:
        import winreg
    except ImportError:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, progid):
            return True
    except OSError:
        return False


def office_provider(extension: str) -> str:
    """返回能处理该扩展名的本机程序名；没有返回空字符串。"""
    extension = extension.lower()
    if extension in ODF_EXTS:
        return ""
    candidates = COM_APPS.get(extension, ())
    with _provider_lock:
        if extension in _provider_cache:
            return _provider_cache[extension]
        found = ""
        for progid, label in candidates:
            if _progid_exists(progid):
                found = label
                break
        _provider_cache[extension] = found
        return found


def office_available() -> bool:
    return any(office_provider(ext) for ext in COM_APPS)


def _com_apps_for(extension: str):
    extension = extension.lower()
    for progid, label in COM_APPS.get(extension, ()):
        if _progid_exists(progid):
            yield progid, label


_RAW_COM_TIMEOUT = os.environ.get("FORMATKIT_COM_TIMEOUT_S")
if _RAW_COM_TIMEOUT is None or _RAW_COM_TIMEOUT.strip() == "":
    COM_TIMEOUT_S = 120.0
else:
    try:
        COM_TIMEOUT_S = max(0.0, float(_RAW_COM_TIMEOUT))
    except ValueError:
        COM_TIMEOUT_S = 120.0


def _com_process_id(app) -> int | None:
    """取 Word/Excel/PowerPoint 进程 PID，用于看门狗强杀。"""
    try:
        import win32process

        hwnd = getattr(app, "Hwnd", None) or getattr(app, "HWND", None)
        if not hwnd:
            return None
        _thread, pid = win32process.GetWindowThreadProcessId(hwnd)
        return int(pid) if pid else None
    except Exception:
        return None


_COM_IMAGE_NAMES = (
    # WPS 会注册 Word.Application 等 ProgID，实际进程是 wps.exe / et.exe / wpp.exe，
    # 只认 WINWORD.EXE 会导致看门狗在装了 WPS 的机器上定位不到进程。
    (("Word", "KWPS"), ("WINWORD.EXE", "wps.exe", "KWPS.EXE")),
    (("Excel", "KET"), ("EXCEL.EXE", "et.exe", "KET.EXE")),
    (("PowerPoint", "KWPP"), ("POWERPNT.EXE", "wpp.exe", "KWPP.EXE")),
)


def _process_image_names(progid: str) -> tuple[str, ...]:
    for prefixes, names in _COM_IMAGE_NAMES:
        if progid.startswith(prefixes):
            return names
    return ()


def _decode_console(data: bytes | None) -> str:
    """中文 Windows 的 tasklist 用 OEM/ANSI 代码页，不能按 UTF-8 硬解。

    Python UTF-8 Mode 下 text=True 会抛 UnicodeDecodeError，标准输出变空，
    PID 兜底就失效了。这里按 mbcs（系统 ANSI）解码，再退回 UTF-8。
    """
    if not data:
        return ""
    for encoding in ("mbcs", "oem", "utf-8"):
        try:
            return data.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue
    return data.decode("utf-8", "replace")


def _tasklist_pids(progid: str) -> set[int]:
    """Hwnd 拿不到时的兜底：按进程名枚举 PID，再用「启动前后差集」定位本次实例。"""
    names = _process_image_names(progid)
    if not names:
        return set()
    import csv
    import subprocess

    found: set[int] = set()
    for image in names:
        try:
            completed = subprocess.run(
                ["tasklist", "/FI", f"IMAGENAME eq {image}", "/FO", "CSV", "/NH"],
                capture_output=True,
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception:
            continue
        for row in csv.reader(_decode_console(completed.stdout).splitlines()):
            if len(row) >= 2 and row[0].upper().endswith(".EXE"):
                try:
                    found.add(int(row[1]))
                except ValueError:
                    pass
    return found


def _pid_has_visible_window(pid: int) -> bool:
    """用户手动打开的 Office 通常有可见主窗口；兜底差集时据此排除，避免误杀。"""
    try:
        import win32gui
        import win32process

        found = []

        def callback(hwnd, _extra):
            if not win32gui.IsWindowVisible(hwnd):
                return True
            _thread, owner = win32process.GetWindowThreadProcessId(hwnd)
            if owner == pid:
                found.append(hwnd)
                return False
            return True

        win32gui.EnumWindows(callback, None)
        return bool(found)
    except Exception:
        return False


def _kill_pids(pids: list[int]) -> None:
    for pid in pids:
        _kill_process_tree(pid)


def _kill_process_tree(pid: int) -> None:
    """只杀脚本自己 DispatchEx 出来的那个 Office 实例，不动用户已开的文档。"""
    import subprocess

    try:
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        pass


def office_to_pdf(
    source: Path, destination: Path, warnings: list[str] | None = None
) -> str:
    """用本机 Office/WPS 导出 PDF，返回实际使用的程序名。

    损坏文件可能让 Office 弹模态框、COM 调用永久挂起；这里：
    1. 打开文档时抑制确认/编码对话框；
    2. 起一个看门狗线程，超时强杀本次 DispatchEx 出来的进程树，
       让挂起的 COM 调用以异常返回，任务不会永久占住线程。
    """
    if os.name != "nt":
        raise RuntimeError("当前系统没有 Office COM 支持")
    import pythoncom
    import win32com.client

    last_error: Exception | None = None
    for progid, label in _com_apps_for(source.suffix):
        pythoncom.CoInitialize()
        app = None
        watchdog: threading.Timer | None = None
        try:
            before = _tasklist_pids(progid) if COM_TIMEOUT_S > 0 else set()
            app = win32com.client.DispatchEx(progid)
            pid = _com_process_id(app)
            # Hwnd 取不到时（部分 WPS/无窗口实例），用启动前后新增的 PID 兜底
            new_pids = _tasklist_pids(progid) - before if not pid else set()
            # 差集里可能有用户刚手动打开的 Office，排除带可见窗口的
            watch_pids = {pid} if pid else {
                item for item in new_pids if not _pid_has_visible_window(item)
            }
            if watch_pids and COM_TIMEOUT_S > 0:
                watchdog = threading.Timer(
                    COM_TIMEOUT_S, _kill_pids, args=(sorted(watch_pids),)
                )
                watchdog.daemon = True
                watchdog.start()
            elif COM_TIMEOUT_S > 0 and warnings is not None:
                warnings.append(
                    "没有定位到本次启动的 Office 进程，超时看门狗未启用；"
                    "如果转换卡住，请在任务管理器结束对应的 Word/Excel/PowerPoint。"
                )
            destination.parent.mkdir(parents=True, exist_ok=True)
            if progid.startswith(("Word", "KWPS")):
                app.Visible = False
                app.DisplayAlerts = 0
                document = app.Documents.Open(
                    str(source),
                    ReadOnly=True,
                    AddToRecentFiles=False,
                    ConfirmConversions=False,
                    NoEncodingDialog=True,
                )
                try:
                    document.ExportAsFixedFormat(str(destination), 17)  # wdExportFormatPDF
                finally:
                    document.Close(False)
            elif progid.startswith(("Excel", "KET")):
                app.Visible = False
                app.DisplayAlerts = False
                workbook = app.Workbooks.Open(
                    str(source), ReadOnly=True, UpdateLinks=0, Notify=False
                )
                try:
                    workbook.ExportAsFixedFormat(0, str(destination))  # xlTypePDF
                finally:
                    workbook.Close(False)
            else:
                presentation = app.Presentations.Open(
                    str(source), WithWindow=False, ReadOnly=True, Untitled=False
                )
                try:
                    presentation.SaveAs(str(destination), 32)  # ppSaveAsPDF
                finally:
                    presentation.Close()
            if destination.is_file() and destination.stat().st_size > 0:
                return label
            raise RuntimeError(f"{label} 导出后没有生成 PDF")
        except Exception as exc:  # noqa: BLE001 - 换下一个候选程序
            last_error = exc
        finally:
            if watchdog is not None:
                watchdog.cancel()
            try:
                if app is not None:
                    app.Quit()
            except Exception:
                pass
            pythoncom.CoUninitialize()
    if last_error:
        raise RuntimeError(f"本机 Office/WPS 导出失败：{last_error}")
    raise RuntimeError("没有可用的 Office/WPS")


# ---------------------------------------------------------------------------
# DOCX / HTML / Markdown 互转（纯 Python）
# ---------------------------------------------------------------------------


def docx_to_html(source: Path, destination: Path) -> None:
    import mammoth

    with source.open("rb") as handle:
        result = mammoth.convert_to_html(handle)
    html = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>{source.stem}</title></head><body>{result.value}</body></html>"
    )
    destination.write_text(html, encoding="utf-8")


def html_to_markdown(source: Path, destination: Path) -> None:
    from markdownify import markdownify

    html = source.read_text(encoding="utf-8", errors="replace")
    markdown = markdownify(
        html,
        heading_style="ATX",
        bullets="-",
        strip=["script", "style"],
    )
    markdown = re.sub(r"\n{3,}", "\n\n", markdown).strip() + "\n"
    destination.write_text(markdown, encoding="utf-8")


def docx_to_markdown(source: Path, destination: Path) -> None:
    import tempfile

    with tempfile.TemporaryDirectory(prefix="formatkit-docx-") as temp_dir:
        html_path = Path(temp_dir) / "document.html"
        docx_to_html(source, html_path)
        html_to_markdown(html_path, destination)


def markdown_to_html(source: Path, destination: Path) -> None:
    import markdown

    text = source.read_text(encoding="utf-8", errors="replace")
    body = markdown.markdown(
        text,
        extensions=["tables", "fenced_code", "sane_lists", "toc", "nl2br"],
    )
    html = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>{source.stem}</title><style>{STORY_CSS}</style></head>"
        f"<body>{body}</body></html>"
    )
    destination.write_text(html, encoding="utf-8")


def _font_archive():
    """保留给需要指定字体的场景；默认渲染走按需子集字体。"""
    import pymupdf

    font_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for name in FONT_CANDIDATES:
        if (font_dir / name).is_file():
            return pymupdf.Archive(str(font_dir))
    return None


def _pick_font() -> tuple[Path, int] | None:
    font_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for name in FONT_CANDIDATES:
        candidate = font_dir / name
        if candidate.is_file():
            return candidate, 0
    return None


def _plain_text(html: str) -> str:
    try:
        from bs4 import BeautifulSoup

        return BeautifulSoup(html, "html.parser").get_text(" ")
    except Exception:
        return re.sub(r"<[^>]+>", " ", html)


def _subset_font(text: str, workdir: Path) -> tuple[str | None, str]:
    """只把用到的字打进 PDF：几万字的中文字体 → 十几 KB，而不是 3.5 MB 整份。

    返回 (字体文件名, 警告)。子集失败不能让中文静默变成方框，必须把原因带回去。
    """
    picked = _pick_font()
    if not picked:
        return None, "本机没有找到可用中文字体，PDF 中的中文可能显示为方框"
    font_file, index = picked
    try:
        from fontTools import subset
        from fontTools.ttLib import TTFont

        try:
            font = TTFont(str(font_file), fontNumber=index)
        except Exception:
            font = TTFont(str(font_file))
        options = subset.Options()
        options.notdef_outline = True
        options.glyph_names = False
        subsetter = subset.Subsetter(options=options)
        subsetter.populate(text=text or " ")
        subsetter.subset(font)
        target = workdir / "cnsub.ttf"
        font.save(str(target))
        return target.name, ""
    except Exception as exc:
        return None, f"字体子集化失败（{type(exc).__name__}），中文可能显示为方框"


def html_to_pdf(source: Path, destination: Path,
                progress: "Callable[[int], None] | None" = None,
                warnings: list[str] | None = None) -> None:
    """HTML → PDF：PyMuPDF Story 排版，中文字体按实际用字做子集后嵌入。

    单个不可拆分元素（超高表格行、超大无断点图片）比页面还高时，Story 可能
    永远返回 more=True 且不消费内容；这里加页数保险丝，避免写爆磁盘。
    """
    import pymupdf

    max_pages = int(os.environ.get("FORMATKIT_MAX_STORY_PAGES", "2000") or 2000)
    html = source.read_text(encoding="utf-8", errors="replace")
    with tempfile.TemporaryDirectory(prefix="formatkit-font-") as temp_dir:
        work = Path(temp_dir)
        font_name, font_warning = _subset_font(_plain_text(html), work)
        if font_warning and warnings is not None:
            warnings.append(font_warning)
        css = STORY_CSS
        archive = None
        if font_name:
            css = (
                STORY_CSS
                + f"\n@font-face {{ font-family: cnsub; src: url({font_name}); }}\n"
                + "body, h1, h2, h3, h4, h5, h6, p, li, td, th { font-family: cnsub, sans-serif; }\n"
            )
            archive = pymupdf.Archive(str(work))
        story = pymupdf.Story(html=html, user_css=css, archive=archive)
        writer = pymupdf.DocumentWriter(str(destination))
        page_rect = pymupdf.paper_rect("a4")
        text_rect = page_rect + (56, 56, -56, -56)
        pages = 0
        try:
            while True:
                pages += 1
                if pages > max_pages:
                    raise RuntimeError(
                        f"排版超过 {max_pages} 页仍未结束，疑似不可拆分元素导致循环；已停止以免写满磁盘"
                    )
                device = writer.begin_page(page_rect)
                more, _ = story.place(text_rect)
                story.draw(device)
                writer.end_page()
                if progress is not None:
                    progress(pages)
                if not more:
                    break
        finally:
            writer.close()


def docx_to_pdf_fallback(source: Path, destination: Path,
                         progress: "Callable[[int], None] | None" = None,
                         warnings: list[str] | None = None) -> None:
    """没有 Office 时的 DOCX→PDF：先还原 HTML，再交给 Story 排版。"""
    import tempfile

    with tempfile.TemporaryDirectory(prefix="formatkit-docx-pdf-") as temp_dir:
        html_path = Path(temp_dir) / "document.html"
        docx_to_html(source, html_path)
        html_to_pdf(html_path, destination, progress=progress, warnings=warnings)


def _data_uri_image(src: str) -> io.BytesIO | None:
    if not src or not src.startswith("data:image/"):
        return None
    try:
        _, payload = src.split(",", 1)
        return io.BytesIO(base64.b64decode(payload))
    except (ValueError, base64.binascii.Error):
        return None


def _add_inline(paragraph, node) -> None:
    from bs4 import NavigableString, Tag

    for child in node.children:
        if isinstance(child, NavigableString):
            text = str(child)
            if text:
                paragraph.add_run(text)
            continue
        if not isinstance(child, Tag):
            continue
        name = child.name.lower()
        if name == "br":
            paragraph.add_run().add_break()
        elif name == "img":
            stream = _data_uri_image(child.get("src", ""))
            if stream:
                try:
                    from docx.shared import Inches

                    paragraph.add_run().add_picture(stream, width=Inches(6.0))
                except Exception:
                    pass
        elif name in {"strong", "b"}:
            run = paragraph.add_run()
            run.bold = True
            _fill_run(run, child)
        elif name in {"em", "i"}:
            run = paragraph.add_run()
            run.italic = True
            _fill_run(run, child)
        elif name == "code":
            run = paragraph.add_run(child.get_text())
            run.font.name = "Consolas"
        elif name == "a":
            run = paragraph.add_run()
            _fill_run(run, child)
            if child.get("href"):
                run.font.underline = True
        else:
            _add_inline(paragraph, child)


def _fill_run(run, node) -> None:
    from bs4 import NavigableString, Tag

    for child in node.children:
        if isinstance(child, NavigableString):
            run.add_text(str(child))
        elif isinstance(child, Tag):
            if child.name == "br":
                run.add_break()
            else:
                run.add_text(child.get_text())


def html_to_docx(source: Path, destination: Path) -> None:
    from bs4 import BeautifulSoup
    from docx import Document
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt

    html = source.read_text(encoding="utf-8", errors="replace")
    soup = BeautifulSoup(html, "html.parser")
    body = soup.body or soup
    document = Document()
    normal = document.styles["Normal"]
    normal.font.name = "宋体"
    normal.font.size = Pt(10.5)
    # 只设 ascii/hAnsi 对中文无效，必须同时写 w:eastAsia
    east_asia = normal.element.get_or_add_rPr().get_or_add_rFonts()
    east_asia.set(qn("w:eastAsia"), "宋体")
    max_image_width = Inches(6.0)

    for node in body.find_all(recursive=False):
        name = node.name.lower() if node.name else ""
        if name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            document.add_heading(node.get_text(" ", strip=True), level=int(name[1]))
        elif name == "p":
            paragraph = document.add_paragraph()
            _add_inline(paragraph, node)
        elif name in {"ul", "ol"}:
            style = "List Number" if name == "ol" else "List Bullet"
            for item in node.find_all("li", recursive=False):
                paragraph = document.add_paragraph(style=style)
                _add_inline(paragraph, item)
        elif name == "table":
            rows = node.find_all("tr")
            if not rows:
                continue
            columns = max(len(row.find_all(["td", "th"])) for row in rows)
            table = document.add_table(rows=len(rows), cols=max(1, columns))
            table.style = "Table Grid"
            for row_index, row in enumerate(rows):
                for column_index, cell in enumerate(row.find_all(["td", "th"])):
                    table.cell(row_index, column_index).text = cell.get_text(" ", strip=True)
        elif name == "pre":
            paragraph = document.add_paragraph()
            run = paragraph.add_run(node.get_text())
            run.font.name = "Consolas"
            run.font.size = Pt(9)
        elif name == "blockquote":
            paragraph = document.add_paragraph()
            run = paragraph.add_run(node.get_text(" ", strip=True))
            run.italic = True
        elif name == "img":
            stream = _data_uri_image(node.get("src", ""))
            if stream:
                try:
                    document.add_picture(stream, width=max_image_width)
                except Exception:
                    pass
        else:
            text = node.get_text(" ", strip=True)
            if text:
                document.add_paragraph(text)

    document.save(destination)


def markdown_to_docx(source: Path, destination: Path) -> None:
    import tempfile

    with tempfile.TemporaryDirectory(prefix="formatkit-md-") as temp_dir:
        html_path = Path(temp_dir) / "document.html"
        markdown_to_html(source, html_path)
        html_to_docx(html_path, destination)


def text_to_docx(source: Path, destination: Path) -> None:
    from docx import Document

    document = Document()
    text = source.read_text(encoding="utf-8", errors="replace")
    for block in re.split(r"\n\s*\n", text):
        lines = [line.rstrip() for line in block.splitlines()]
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        if not lines:
            continue
        paragraph = document.add_paragraph()
        for index, line in enumerate(lines):
            if index:
                paragraph.add_run().add_break()
            paragraph.add_run(line)
    document.save(destination)


def text_to_html(source: Path, destination: Path) -> None:
    from html import escape

    text = source.read_text(encoding="utf-8", errors="replace")
    paragraphs = "".join(
        "<p>{}</p>".format("<br>".join(escape(line) for line in block.splitlines()))
        for block in re.split(r"\n\s*\n", text)
        if block.strip()
    )
    html = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>{source.stem}</title><style>{STORY_CSS}</style></head>"
        f"<body>{paragraphs}</body></html>"
    )
    destination.write_text(html, encoding="utf-8")


def markdown_to_pdf(source: Path, destination: Path,
                    progress: "Callable[[int], None] | None" = None,
                    warnings: list[str] | None = None) -> None:
    import tempfile

    with tempfile.TemporaryDirectory(prefix="formatkit-md-pdf-") as temp_dir:
        html_path = Path(temp_dir) / "document.html"
        markdown_to_html(source, html_path)
        html_to_pdf(html_path, destination, progress=progress, warnings=warnings)


def text_to_pdf(source: Path, destination: Path,
                progress: "Callable[[int], None] | None" = None,
                warnings: list[str] | None = None) -> None:
    import tempfile

    with tempfile.TemporaryDirectory(prefix="formatkit-txt-pdf-") as temp_dir:
        html_path = Path(temp_dir) / "document.html"
        text_to_html(source, html_path)
        html_to_pdf(html_path, destination, progress=progress, warnings=warnings)