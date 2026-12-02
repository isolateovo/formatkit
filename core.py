from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO
from urllib.parse import unquote

from errors import JobCancelled
from engines import Engines
import lightconvert


IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
OFFICE_PDF_EXTS = {".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".odt", ".ods", ".odp"}
DOCX_SEMANTIC_EXTS = {".docx"}
HTML_SEMANTIC_EXTS = {".md", ".markdown", ".txt", ".html", ".htm"}
SUPPORTED_EXTS = (
    IMAGE_EXTS
    | OFFICE_PDF_EXTS
    | DOCX_SEMANTIC_EXTS
    | HTML_SEMANTIC_EXTS
    | {".pdf"}
)
TARGETS = {
    "pdf": ".pdf",
    "docx": ".docx",
    "xlsx": ".xlsx",
    "md": ".md",
    "txt": ".txt",
    "html": ".html",
}
MAX_UPLOAD_BYTES = 200 * 1024 * 1024
MAX_FILES_PER_JOB = 50


class Pdf2DocxProgress(logging.Handler):
    """把 pdf2docx 自带的「(i/N) Page x」日志翻译成任务进度。

    pdf2docx 不提供回调，但每页都会写一条日志；按线程绑定回调，
    并发跑多个 PDF→Word 时不会串台。
    """

    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self._callbacks: dict[int, Any] = {}
        self._phase: dict[int, str] = {}
        self._lock = threading.Lock()
        self._active = 0
        self._previous_level: int | None = None

    def bind(self, thread_id: int, callback) -> None:
        with self._lock:
            self._callbacks[thread_id] = callback
            self._phase[thread_id] = "open"
            self._active += 1
            if self._active == 1:
                root = logging.getLogger()
                # pdf2docx 用 root logger 打 INFO；默认 WARNING 级别会把进度日志吞掉
                if root.level > logging.INFO or root.level == logging.NOTSET:
                    self._previous_level = root.level
                    root.setLevel(logging.INFO)

    def unbind(self, thread_id: int) -> None:
        with self._lock:
            self._callbacks.pop(thread_id, None)
            self._phase.pop(thread_id, None)
            self._active = max(0, self._active - 1)
            if self._active == 0 and self._previous_level is not None:
                logging.getLogger().setLevel(self._previous_level)
                self._previous_level = None

    def emit(self, record: logging.LogRecord) -> None:
        thread_id = record.thread
        with self._lock:
            callback = self._callbacks.get(thread_id)
        if callback is None:
            return
        try:
            message = record.getMessage()
            if "[3/4]" in message:
                with self._lock:
                    self._phase[thread_id] = "parse"
                callback(0.10)
                return
            if "[4/4]" in message:
                with self._lock:
                    self._phase[thread_id] = "make"
                callback(0.70)
                return
            match = re.search(r"\((\d+)/(\d+)\)\s+Page", message)
            if match:
                index, total = int(match.group(1)), max(1, int(match.group(2)))
                with self._lock:
                    phase = self._phase.get(thread_id, "parse")
                ratio = min(1.0, index / total)
                callback(0.10 + 0.55 * ratio if phase == "parse" else 0.70 + 0.25 * ratio)
        except JobCancelled:
            raise
        except Exception:
            pass


_PDF2DOCX_PROGRESS = Pdf2DocxProgress()
logging.getLogger().addHandler(_PDF2DOCX_PROGRESS)


def worker_count() -> int:
    """转换并发度：转换大多在子进程里跑，留一半核给界面与系统。"""
    cpu = os.cpu_count() or 4
    return max(2, min(6, cpu // 2))

LEVEL_LABELS = {
    "high": "高",
    "medium": "中",
    "low": "低",
    "none": "不适用",
}


_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL"} | {
    f"COM{i}" for i in range(1, 10)
} | {f"LPT{i}" for i in range(1, 10)}


def safe_filename(name: str, fallback: str = "file") -> str:
    name = Path(name).name
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    if not name:
        name = fallback
    stem, suffix = Path(name).stem, Path(name).suffix
    if stem.upper() in _RESERVED_NAMES or re.fullmatch(r"(COM|LPT)[1-9]", stem.upper()):
        stem = "_" + stem
    if len(stem) > 120:
        stem = stem[:120]
    return f"{stem}{suffix}"


def unique_path(folder: Path, stem: str, suffix: str) -> Path:
    """原子地占住一个不重名的输出路径。

    并发任务会在几十秒后才真正写文件，单纯「先查存在、再返回」会让两个同名任务
    选中同一个路径，后写完的把先写完的覆盖掉。这里用 O_CREAT|O_EXCL 当场建占位文件，
    由操作系统保证只有一个任务能拿到这个名字；失败时调用方负责删除占位。
    """
    index = 0
    while True:
        name = stem if index == 0 else f"{stem}_{index}"
        candidate = folder / f"{name}{suffix}"
        if suffix.lower() == ".md" and (folder / f"{name}_media").exists():
            index += 1
            continue
        try:
            handle = os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            index += 1
            continue
        os.close(handle)
        return candidate


def fidelity(
    layout: str,
    content: str,
    editable: str,
    summary: str,
) -> dict:
    return {
        "layout": layout,
        "content": content,
        "editable": editable,
        "labels": {
            "layout": LEVEL_LABELS[layout],
            "content": LEVEL_LABELS[content],
            "editable": LEVEL_LABELS[editable],
        },
        "summary": summary,
    }


def default_output_dir() -> Path:
    """选一个真实可写的输出目录：优先程序旁（便携），再退到「文档」。"""
    candidates: list[Path] = []
    if getattr(__import__("sys"), "frozen", False):
        candidates.append(Path(__import__("sys").executable).resolve().parent / "FormatKit_输出")
    candidates.append(Path.home() / "Documents" / "FormatKit_输出")
    candidates.append(Path.home() / "FormatKit_输出")
    for preferred in candidates:
        try:
            preferred.mkdir(parents=True, exist_ok=True)
            probe = preferred / ".write-test"
            probe.write_bytes(b"")
            probe.unlink(missing_ok=True)
            return preferred
        except OSError:
            continue
    fallback = Path(tempfile.gettempdir()) / "FormatKit_输出"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def _kill_tree(pid: int) -> None:
    """杀掉子进程整棵树：LibreOffice 的 soffice.exe 只是壳，soffice.bin 才是干活的。"""
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        else:
            os.kill(pid, 9)
    except Exception:
        pass


def _run_command(command: list[str], timeout: int = 240, cwd: Path | None = None,
                     cancel=None) -> str:
    process = subprocess.Popen(
        command,
        cwd=str(cwd) if cwd else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    deadline = time.monotonic() + timeout
    while True:
        try:
            stdout, stderr = process.communicate(timeout=0.3)
            break
        except subprocess.TimeoutExpired:
            if cancel is not None and cancel():
                _kill_tree(process.pid)
                try:
                    process.kill()
                except Exception:
                    pass
                try:
                    process.communicate(timeout=5)
                except Exception:
                    pass
                raise JobCancelled("用户取消，已终止子进程")
            if time.monotonic() >= deadline:
                _kill_tree(process.pid)
                try:
                    process.kill()
                except Exception:
                    pass
                try:
                    process.communicate(timeout=5)
                except Exception:
                    pass
                raise RuntimeError(
                    f"转换超过 {timeout} 秒仍未完成，已终止子进程。"
                    "文件过大或版面过于复杂时可以只转换前几页，或改用其它目标格式。"
                )
    output = ((stdout or "") + "\n" + (stderr or "")).strip()
    if process.returncode != 0:
        raise RuntimeError(output[-1200:] or f"命令退出码 {process.returncode}")
    return output


def _scaled_timeout(source: Path, base: int = 120, per_mb: float = 4.0, cap: int = 900) -> int:
    """按文件体积放宽超时，但仍有硬上限，避免大文件被 240s 误杀。"""
    try:
        megabytes = source.stat().st_size / (1024 * 1024)
    except OSError:
        megabytes = 0
    return int(min(cap, max(base, base + megabytes * per_mb)))


def inspect_pdf(path: Path) -> dict:
    """预检页数/文字层。大文件按“已确定有文字”提前退出，避免整本提取。

    扫描件判定用「有文字页占比」而不是「总字数 ≥ 页数×20」：
    设计图、乐谱、图表混合 PDF 每页字数很少，旧阈值会把真文本 PDF 误杀。
    """
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz  # type: ignore

    result = {
        "pages": 0,
        "characters": 0,
        "textual": False,
        "scanned": False,
        "encrypted": False,
    }
    try:
        document = fitz.open(path)
    except Exception as exc:
        result["error"] = f"无法读取 PDF：{exc}"
        return result
    try:
        result["encrypted"] = bool(document.needs_pass)
        if document.needs_pass:
            result["error"] = "PDF 已加密，当前版本不处理密码文件"
            return result
        pages = document.page_count
        characters = 0
        pages_with_text = 0
        checked_pages = 0
        early_exit = False
        for page in document:
            checked_pages += 1
            length = len(page.get_text("text").strip())
            characters += length
            if length >= 1:
                pages_with_text += 1
            # 文字量已经足够证明是可提取文本，不必再扫完剩余页
            if characters >= max(400, pages * 30):
                early_exit = True
                break
        result["pages"] = pages
        result["characters"] = characters
        result["checked_pages"] = checked_pages
        result["partial"] = bool(early_exit and checked_pages < pages)
        result["pages_without_text"] = max(0, checked_pages - pages_with_text)
        if early_exit:
            result["textual"] = True
        else:
            ratio = (pages_with_text / pages) if pages else 0.0
            # 有文字的页占比够高，且平均每页至少两个字，才认为有文字层。
            # 纯扫描件即使带页码（每页 1~2 个字符）也过不了 pages*2 这条线。
            result["textual"] = (
                characters >= 20 and ratio >= 0.2 and characters >= pages * 2
            )
        result["scanned"] = pages > 0 and not result["textual"]
        return result
    finally:
        document.close()


def _pdf_text(path: Path, markdown: bool = False) -> str:
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz  # type: ignore

    document = fitz.open(path)
    try:
        parts: list[str] = []
        for index, page in enumerate(document, start=1):
            content = page.get_text("text").strip()
            if markdown:
                parts.append(f"<!-- 第 {index} 页 -->\n\n{content}")
            else:
                parts.append(content)
        return ("\n\n" if markdown else "\n\n").join(part for part in parts if part)
    finally:
        document.close()


def _pdf2docx_options() -> dict:
    """不启用 pdf2docx 的多进程：源码调试时 8 核 × 4 并发会拉起十几个重进程，
    实测还会在 spawn 下重新执行入口。单进程稳定，50 页也在十几秒内。"""
    return {}


def _pymupdf():
    try:
        import pymupdf
    except ImportError:  # 兼容只装了旧包名 fitz 的环境
        import fitz as pymupdf  # type: ignore
    return pymupdf


_MD_IMAGE = re.compile(r"(!\[[^\]]*\]\()([^)\s]+)(\s+\"[^\"]*\")?\)")
_HTML_IMAGE = re.compile(r'(<img[^>]+src=)"([^"]+)"', re.IGNORECASE)


def _flatten_media(media_dir: Path) -> None:
    """把 media/media/xx.png 这类多套一层的结果压平，引用才稳定。"""
    if not media_dir.is_dir():
        return
    for child in list(media_dir.rglob("*")):
        if child.is_dir() or child.parent == media_dir:
            continue
        target = media_dir / child.name
        index = 1
        while target.exists():
            target = media_dir / f"{child.stem}_{index}{child.suffix}"
            index += 1
        child.replace(target)
    for child in sorted(media_dir.rglob("*"), key=lambda item: -len(item.parts)):
        if child.is_dir() and child != media_dir:
            try:
                child.rmdir()
            except OSError:
                pass


def _relativize_media(markdown_path: Path, media_dir: Path) -> list[str]:
    """图片链接改成相对 Markdown 的路径，返回仍指向本机绝对路径的条目。"""
    if not media_dir.is_dir():
        return []
    _flatten_media(media_dir)
    names = {item.name for item in media_dir.iterdir() if item.is_file()}
    text = markdown_path.read_text(encoding="utf-8")
    missing: list[str] = []

    def fix(target: str) -> str:
        clean = unquote(target).replace("\\", "/")
        base = Path(clean).name
        if base in names:
            return f"{media_dir.name}/{base}"
        if re.match(r"^[A-Za-z]:", target) or target.startswith("/"):
            missing.append(target)
        return target

    def replace_md(match: re.Match) -> str:
        return f"{match.group(1)}{fix(match.group(2))}{match.group(3) or ''})"

    text = _MD_IMAGE.sub(replace_md, text)
    text = _HTML_IMAGE.sub(lambda m: f'{m.group(1)}"{fix(m.group(2))}"', text)
    markdown_path.write_text(text, encoding="utf-8")
    return missing


_LOCAL_MD_IMAGE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)")
_LOCAL_HTML_IMAGE = re.compile(r'<img[^>]+src="([^"]+)"', re.IGNORECASE)
_REMOTE_IMAGE = re.compile(r"^(?:https?:|data:|file:|#)", re.IGNORECASE)


def _local_image_refs(path: Path) -> list[str]:
    """找出 HTML/Markdown 里指向本机相对路径的图片，转换不会自动打包它们。"""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    refs = _LOCAL_MD_IMAGE.findall(text) + _LOCAL_HTML_IMAGE.findall(text)
    return [ref for ref in refs if ref and not _REMOTE_IMAGE.match(ref)]


def _pdf_to_markdown(source: Path, destination: Path, media_dir: Path) -> bool:
    """用 pymupdf4llm 输出带标题层级、表格和插图的 Markdown。

    拿不到 pymupdf4llm 时返回 False，让调用方退回纯文本提取。
    """
    try:
        from pymupdf4llm.helpers.pymupdf_rag import to_markdown
    except ImportError:
        return False

    pymupdf = _pymupdf()
    document = pymupdf.open(source)
    try:
        markdown = to_markdown(
            document,
            write_images=True,
            image_path=str(media_dir) + os.sep,
            image_format="png",
            page_separators=True,
            show_progress=False,
        )
    finally:
        document.close()
    destination.write_text(markdown.rstrip() + "\n", encoding="utf-8")
    if media_dir.is_dir() and not any(media_dir.iterdir()):
        media_dir.rmdir()
    else:
        _relativize_media(destination, media_dir)
    return True


def _sheet_name(page_index: int, table_index: int, used: set[str]) -> str:
    base = f"第{page_index}页-表{table_index}"
    name = re.sub(r'[\\/*?:\[\]]', "_", base)[:31]
    candidate = name
    index = 1
    while candidate in used:
        suffix = f"-{index}"
        candidate = name[: 31 - len(suffix)] + suffix
        index += 1
    used.add(candidate)
    return candidate


def _excel_cell_value(cell, value):
    """写单元格时挡住公式注入：PDF 原文以 = + - @ 开头的文本必须按字符串存。"""
    cell.value = value
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        cell.data_type = "s"
    return cell


def _pdf_to_excel(source: Path, destination: Path) -> dict:
    """抽取 PDF 里的表格写成 Excel；没有表格时导出分页文字，避免空文件。"""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    pymupdf = _pymupdf()
    workbook = Workbook()
    workbook.remove(workbook.active)
    used_names: set[str] = set()
    table_count = 0
    page_texts: list[tuple[int, str]] = []

    document = pymupdf.open(source)
    try:
        for page_index, page in enumerate(document, start=1):
            page_texts.append((page_index, page.get_text("text")))
            finder = page.find_tables()
            for table_index, table in enumerate(getattr(finder, "tables", []) or [], start=1):
                rows = table.extract() or []
                if not rows:
                    continue
                table_count += 1
                sheet = workbook.create_sheet(_sheet_name(page_index, table_index, used_names))
                for row_index, row in enumerate(rows, start=1):
                    for column_index, value in enumerate(row, start=1):
                        cell = _excel_cell_value(sheet.cell(row=row_index, column=column_index), value)
                        cell.alignment = Alignment(wrap_text=True, vertical="top")
                        if row_index == 1:
                            cell.font = Font(bold=True)
                            cell.fill = PatternFill("solid", fgColor="E8F4F0")
    finally:
        document.close()

    if table_count == 0:
        sheet = workbook.create_sheet("文本")
        row = 1
        for page_index, text in page_texts:
            content = (text or "").strip()
            if not content:
                continue
            _excel_cell_value(sheet.cell(row=row, column=1), f"第 {page_index} 页").font = Font(bold=True)
            row += 1
            for line in content.splitlines():
                _excel_cell_value(sheet.cell(row=row, column=1), line)
                row += 1
            row += 1
        sheet.column_dimensions["A"].width = 90

    for sheet in workbook.worksheets:
        for column_cells in sheet.iter_cols():
            length = 0
            for cell in column_cells:
                value = "" if cell.value is None else str(cell.value)
                length = max(length, min(len(value), 80))
            sheet.column_dimensions[column_cells[0].column_letter].width = min(70, max(10, length + 2))

    workbook.save(destination)
    return {"tables": table_count, "pages": len(page_texts)}


def _copy_image_to_pdf(source: Path, destination: Path) -> int:
    """图片转 PDF，返回写入页数。

    - 应用 EXIF Orientation，竖拍照片不会躺倒；
    - 多帧 TIFF / 动画 WebP 每帧一页，不再静默只保留第一帧；
    - 透明区域铺白底。
    """
    from PIL import Image, ImageOps, ImageSequence

    frames = []
    with Image.open(source) as image:
        for index, frame in enumerate(ImageSequence.Iterator(image)):
            if index >= 200:
                break
            page = frame.copy()
            try:
                page = ImageOps.exif_transpose(page)
            except Exception:
                pass
            if page.mode in {"RGBA", "LA"} or (
                page.mode == "P" and "transparency" in page.info
            ):
                rgba = page.convert("RGBA")
                background = Image.new("RGB", rgba.size, "white")
                background.paste(rgba, mask=rgba.getchannel("A"))
                page = background
            else:
                page = page.convert("RGB")
            frames.append(page)
    if not frames:
        raise RuntimeError("图片没有可读取的帧")
    first, rest = frames[0], frames[1:]
    first.save(
        destination, "PDF", resolution=150.0,
        save_all=bool(rest), append_images=rest,
    )
    return len(frames)


def _convert_with_soffice(source: Path, destination: Path, engines: Engines, cancel=None) -> None:
    if not engines.soffice:
        raise RuntimeError("缺少 LibreOffice")
    with tempfile.TemporaryDirectory(prefix="soffice-") as temp_dir:
        work = Path(temp_dir)
        profile = work / "profile"
        output = work / "output"
        profile.mkdir()
        output.mkdir()
        command = [
            engines.soffice,
            "--headless",
            "--nologo",
            "--nodefault",
            "--nolockcheck",
            f"-env:UserInstallation={profile.as_uri()}",
            "--convert-to",
            "pdf",
            "--outdir",
            str(output),
            str(source),
        ]
        _run_command(command, timeout=_scaled_timeout(source), cancel=cancel)
        candidates = sorted(
            output.glob("*.pdf"),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
        if not candidates:
            raise RuntimeError("LibreOffice 已完成但未找到 PDF 产物")
        shutil.copy2(candidates[0], destination)


def _pandoc_convert(
    source: Path,
    destination: Path,
    source_format: str,
    target_format: str,
    engines: Engines,
    cancel=None,
) -> None:
    if not engines.pandoc:
        raise RuntimeError("缺少 Pandoc")
    command = [
        engines.pandoc,
        str(source),
        "-f",
        source_format,
        "-t",
        target_format,
        "-o",
        str(destination),
    ]
    if target_format == "html":
        command.extend(["--standalone", "--embed-resources"])
    if source_format == "docx" and target_format == "gfm":
        media = destination.parent / f"{destination.stem}_media"
        command.extend([f"--extract-media={media}"])
    _run_command(command, timeout=_scaled_timeout(source, base=60, per_mb=2, cap=300), cancel=cancel)
    if not destination.is_file():
        raise RuntimeError("Pandoc 未生成目标文件")


@dataclass
class Upload:
    id: str
    name: str
    path: Path
    size: int
    created_at: float = field(default_factory=time.time)

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "size": self.size,
            "extension": self.path.suffix.lower(),
        }


@dataclass
class Job:
    id: str
    upload_id: str
    name: str
    source: Path
    target: str
    output_dir: Path
    status: str = "queued"
    progress: int = 0
    engine: str = ""
    output: Path | None = None
    archive: Path | None = None
    reserved: Path | None = None
    cancel_requested: bool = False
    report: dict = field(default_factory=dict)
    error: str = ""
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None

    def as_dict(self) -> dict:
        outputs = []
        if self.output and self.output.exists():
            outputs.append({"name": self.output.name, "primary": True})
            if self.output.suffix.lower() == ".md":
                media = self.output.with_name(f"{self.output.stem}_media")
                if media.is_dir():
                    outputs.append({"name": media.name, "primary": False})
        return {
            "id": self.id,
            "name": self.name,
            "target": self.target,
            "status": self.status,
            "progress": self.progress,
            "engine": self.engine,
            "output_name": self.output.name if self.output else "",
            "has_media": bool(
                self.output
                and self.output.suffix.lower() == ".md"
                and self.output.with_name(f"{self.output.stem}_media").is_dir()
            ),
            "outputs": outputs,
            "report": self.report,
            "error": self.error,
            "elapsed": round(
                (self.finished_at or time.time()) - (self.started_at or self.created_at),
                1,
            ),
        }


class ConversionService:
    def __init__(
        self,
        engines: Engines | None = None,
        output_dir: Path | None = None,
        work_parent: Path | None = None,
    ) -> None:
        self.engines = engines or Engines()
        self.output_dir = (output_dir or default_output_dir()).resolve()
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self._cleanup_stale_temp()
        self._temp = tempfile.TemporaryDirectory(
            prefix="formatkit-",
            dir=str(work_parent) if work_parent else None,
            ignore_cleanup_errors=True,
        )
        self.work_root = Path(self._temp.name)
        self.upload_dir = self.work_root / "uploads"
        self.upload_dir.mkdir()
        self.uploads: dict[str, Upload] = {}
        self.jobs: dict[str, Job] = {}
        self._lock = threading.RLock()
        self._pdf_cache: dict[str, dict] = {}
        self._pdf_events: dict[str, threading.Event] = {}
        self._executor = ThreadPoolExecutor(
            max_workers=worker_count(), thread_name_prefix="formatkit"
        )
        # 预检单独用一个小池：它不该排在转换任务后面，也不该占 HTTP 线程
        self._inspect_pool = ThreadPoolExecutor(
            max_workers=2, thread_name_prefix="formatkit-inspect"
        )

    def refresh_engines(self) -> None:
        """装完引擎包后重新探测，让新能力立刻进入预检与转换。"""
        self.engines.refresh()

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)
        self._inspect_pool.shutdown(wait=False, cancel_futures=True)
        try:
            self._temp.cleanup()
        except OSError:
            # 运行中的转换仍占用临时文件时，交给系统临时目录回收
            pass

    def add_upload_file(self, name: str, source: Path) -> Upload:
        """接收已落盘的临时文件，直接移进 uploads，避免再复制一遍。"""
        original = safe_filename(name)
        extension = Path(original).suffix.lower()
        if extension not in SUPPORTED_EXTS:
            raise ValueError(f"暂不支持 {extension or '无扩展名'} 文件")
        try:
            size = source.stat().st_size
        except OSError as exc:
            raise ValueError("上传文件已丢失，请重试") from exc
        if size == 0:
            raise ValueError("不能上传空文件")
        if size > MAX_UPLOAD_BYTES:
            raise ValueError("单个文件不能超过 200 MB")
        upload_id = uuid.uuid4().hex
        target = self.upload_dir / f"{upload_id}{extension}"
        try:
            os.replace(source, target)
        except OSError:
            shutil.move(str(source), str(target))
        item = Upload(upload_id, original, target, size)
        with self._lock:
            self.uploads[upload_id] = item
        # 上传完就在后台预热预检，用户选格式时通常已经算好
        self._schedule_inspect(item)
        return item

    def add_upload(self, name: str, stream: BinaryIO) -> Upload:
        original = safe_filename(name)
        extension = Path(original).suffix.lower()
        if extension not in SUPPORTED_EXTS:
            raise ValueError(f"暂不支持 {extension or '无扩展名'} 文件")
        upload_id = uuid.uuid4().hex
        target = self.upload_dir / f"{upload_id}{extension}"
        size = 0
        with target.open("wb") as handle:
            while chunk := stream.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    target.unlink(missing_ok=True)
                    raise ValueError("单个文件不能超过 200 MB")
                handle.write(chunk)
        if size == 0:
            target.unlink(missing_ok=True)
            raise ValueError("不能上传空文件")
        item = Upload(upload_id, original, target, size)
        with self._lock:
            self.uploads[upload_id] = item
        # 上传完就在后台预热预检，用户选格式时通常已经算好
        self._schedule_inspect(item)
        return item

    def preflight(self, upload_id: str, target: str, blocking: bool = True) -> dict:
        if target not in TARGETS:
            raise ValueError("未知目标格式")
        upload = self._get_upload(upload_id)
        source_ext = upload.path.suffix.lower()
        output_ext = TARGETS[target]
        result = {
            "file_id": upload.id,
            "name": upload.name,
            "source_ext": source_ext,
            "target": target,
            "can_convert": False,
            "status": "unsupported",
            "engine": "—",
            "fidelity": None,
            "warnings": [],
            "details": {},
        }

        if source_ext == output_ext:
            result["warnings"].append("源文件和目标格式相同")
            result["status"] = "skip"
            return result

        if source_ext in OFFICE_PDF_EXTS:
            if target == "pdf":
                return self._preflight_office_pdf(result, source_ext)
            if source_ext not in DOCX_SEMANTIC_EXTS or target not in {"md", "html"}:
                result["warnings"].append("Office 文档当前只提供转 PDF")
                return result

        if source_ext in {".md", ".markdown", ".html", ".htm", ".txt"} and target == "pdf":
            if not self.engines.pymupdf:
                result["warnings"].append("未安装 PyMuPDF")
                return result
            result.update({
                "can_convert": True,
                "status": "ready",
                "engine": "PyMuPDF Story",
                "fidelity": fidelity(
                    "medium",
                    "high",
                    "high",
                    "按 HTML 结构排版，支持标题、列表、表格、代码块和图片；复杂 CSS 与网页脚本会简化。",
                ),
            })
            return result

        if source_ext in IMAGE_EXTS:
            if target != "pdf":
                result["warnings"].append("图片当前只提供转 PDF")
                return result
            if not self.engines.pillow:
                result["warnings"].append("未检测到 Pillow")
                return result
            result.update({
                "can_convert": True,
                "status": "ready",
                "engine": "Pillow",
                "fidelity": fidelity(
                    "high",
                    "high",
                    "none",
                    "保留图片本身的外观和分辨率，不包含 OCR 文字层。",
                ),
            })
            return result

        if source_ext == ".pdf":
            pdf_info = self._inspect(upload, blocking=blocking)
            if pdf_info is None:
                result["pending"] = True
                result["status"] = "checking"
                return result
            result["details"] = pdf_info
            if pdf_info.get("error"):
                result["warnings"].append(pdf_info["error"])
                return result
            if pdf_info.get("partial"):
                checked = pdf_info.get("checked_pages") or pdf_info.get("pages") or 0
                result["warnings"].append(
                    f"文件较大，预检只抽查了前 {checked} 页；其余页面若为扫描件不会做 OCR。"
                )
            elif pdf_info.get("pages_without_text"):
                result["warnings"].append(
                    f"检测到 {pdf_info['pages_without_text']} 页没有可提取文字"
                    "（可能是扫描页），这些页面不会做 OCR，转换后请检查。"
                )
            if pdf_info["scanned"]:
                result["warnings"].append(
                    "这是扫描版或没有可用文字层的 PDF。当前版本按你的要求不提供扫描 PDF 转 Word/文本，请先使用 OCR 工具添加文字层。"
                )
                result["status"] = "scan_unsupported"
                return result
            if target == "docx":
                if not self.engines.pdf2docx:
                    result["warnings"].append("未安装 pdf2docx")
                    return result
                result.update({
                    "can_convert": True,
                    "status": "ready",
                    "engine": "pdf2docx",
                    "fidelity": fidelity(
                        "medium",
                        "high",
                        "medium",
                        "尽力重建段落、表格和图片；公式、分栏、页眉页脚可能偏移，需要人工校对。",
                    ),
                    "warnings": result["warnings"] + [
                        "PDF 不保存 Word 的原始结构，转换结果是按版面重建，不承诺 100% 还原。"
                    ],
                })
                return result
            if target == "xlsx":
                if not (self.engines.pymupdf and getattr(self.engines, "openpyxl", False)):
                    result["warnings"].append("缺少 PDF 表格抽取引擎（PyMuPDF / openpyxl）")
                    return result
                result.update({
                    "can_convert": True,
                    "status": "ready",
                    "engine": "PyMuPDF + openpyxl",
                    "fidelity": fidelity(
                        "low",
                        "medium",
                        "high",
                        "抽取页面里有边框的表格写成工作表；没有表格时导出分页文字。合并单元格与跨页表格需要核对。",
                    ),
                    "warnings": [
                        "PDF 不保存表格的行列语义，抽取结果按视觉边框推断，请抽查对齐情况。"
                    ],
                })
                return result
            if target == "md":
                if not self.engines.pymupdf:
                    result["warnings"].append("未安装 PyMuPDF")
                    return result
                llm_ready = bool(getattr(self.engines, "pymupdf4llm", False))
                result.update({
                    "can_convert": True,
                    "status": "ready",
                    "engine": "pymupdf4llm" if llm_ready else "PyMuPDF",
                    "fidelity": fidelity(
                        "medium" if llm_ready else "low",
                        "high",
                        "high",
                        (
                            "按版面推断标题层级、列表与表格，插图单独导出到 _media 目录；"
                            "复杂分栏顺序仍可能需要人工调整。"
                        )
                        if llm_ready
                        else "提取可搜索文字；复杂版式、表格视觉结构不会完整保留。",
                    ),
                })
                return result
            if target == "txt":
                if not self.engines.pymupdf:
                    result["warnings"].append("未安装 PyMuPDF")
                    return result
                result.update({
                    "can_convert": True,
                    "status": "ready",
                    "engine": "PyMuPDF",
                    "fidelity": fidelity(
                        "low",
                        "high",
                        "high",
                        "提取可搜索文字；复杂版式、表格视觉结构不会完整保留。",
                    ),
                })
                return result
            result["warnings"].append("PDF 当前提供转 Word、Excel、Markdown 或 TXT")
            return result

        if source_ext in DOCX_SEMANTIC_EXTS | HTML_SEMANTIC_EXTS:
            if source_ext == ".docx" and target not in {"md", "html"}:
                result["warnings"].append("DOCX 当前提供转 PDF、Markdown 或 HTML")
                return result
            if source_ext != ".docx" and target not in {"docx", "html", "md"}:
                result["warnings"].append("当前文本/网页格式提供转 DOCX、HTML 或 Markdown")
                return result
            if self.engines.pandoc and source_ext != ".txt":
                result.update({
                    "can_convert": True,
                    "status": "ready",
                    "engine": "Pandoc",
                    "fidelity": fidelity(
                        "medium",
                        "high",
                        "high",
                        "优先保留标题、列表、表格、链接和图片；复杂分栏、文本框和精确定位会降级。",
                    ),
                })
                return result
            if self._light_semantic_ready(source_ext, target):
                result.update({
                    "can_convert": True,
                    "status": "ready",
                    "engine": "内置转换",
                    "fidelity": fidelity(
                        "medium",
                        "high",
                        "high",
                        "用内置解析器还原标题、段落、列表、表格和图片；样式细节比 Pandoc 略简化。",
                    ),
                    "warnings": ["未安装 Pandoc，当前使用内置转换；安装语义引擎包可提升保真度。"],
                })
                return result
            result["warnings"].append("缺少转换引擎：请安装 Pandoc 增强包")
            return result

        result["warnings"].append("当前版本不支持这个转换方向")
        return result

    def _light_semantic_ready(self, source_ext: str, target: str) -> bool:
        """不装 Pandoc 时，内置库是否能完成这条转换。"""
        docx_ready = bool(getattr(self.engines, "mammoth", False))
        md_ready = bool(getattr(self.engines, "markdownify", False))
        writer_ready = bool(getattr(self.engines, "python_docx", False))
        markdown_lib = bool(getattr(self.engines, "markdown_lib", False))
        bs4_ready = bool(getattr(self.engines, "bs4", False))

        if source_ext == ".docx":
            return docx_ready and (target == "html" or md_ready)
        if source_ext in {".md", ".markdown"}:
            if target == "docx":
                return writer_ready and markdown_lib and bs4_ready
            if target == "html":
                return markdown_lib
            return False
        if source_ext == ".txt":
            if target == "docx":
                return writer_ready
            if target == "html":
                return True
            if target == "md":
                return True
            return False
        if source_ext in {".html", ".htm"}:
            if target == "md":
                return md_ready
            if target == "docx":
                return writer_ready and bs4_ready
            return False
        return False

    def _soffice_usable(self) -> bool:
        return bool(self.engines.soffice) and bool(getattr(self.engines, "soffice_runtime_ready", False))

    def _preflight_office_pdf(self, result: dict, source_ext: str) -> dict:
        if source_ext in lightconvert.ODF_EXTS:
            if self._soffice_usable():
                result.update({
                    "can_convert": True,
                    "status": "ready",
                    "engine": "LibreOffice",
                    "fidelity": fidelity(
                        "high", "high", "none",
                        "尽量保留分页、字体、表格和图片；字体缺失时可能发生替换。",
                    ),
                })
                return result
            result["warnings"].append("ODF 文档需要 LibreOffice 增强引擎，请先点右上角安装")
            return result

        provider = lightconvert.office_provider(source_ext)
        if provider:
            result.update({
                "can_convert": True,
                "status": "ready",
                "engine": provider,
                "fidelity": fidelity(
                    "high", "high", "none",
                    f"调用本机 {provider} 直接导出 PDF，版式、字体与表格按本机程序渲染。",
                ),
            })
            return result

        if self._soffice_usable():
            result.update({
                "can_convert": True,
                "status": "ready",
                "engine": "LibreOffice",
                "fidelity": fidelity(
                    "high", "high", "none",
                    "尽量保留分页、字体、表格和图片；字体缺失时可能发生替换。",
                ),
            })
            return result

        if source_ext in {".docx"} and getattr(self.engines, "mammoth", False):
            result.update({
                "can_convert": True,
                "status": "ready",
                "engine": "内置排版",
                "fidelity": fidelity(
                    "medium", "high", "none",
                    "把 DOCX 还原为 HTML 再排版成 PDF：文字、段落、列表、表格和图片都在，"
                    "分页位置与复杂表格的宽度会和 Word 略有差异。",
                ),
                "warnings": [
                    "本机没有 Office/WPS，当前用内置排版；安装 Office/WPS 或 LibreOffice 引擎包可获得 Word 级保真。"
                ],
            })
            return result

        result["warnings"].append(
            "本机没有 Office/WPS，也没有安装 LibreOffice 引擎包，这类文档暂时无法转 PDF。"
        )
        return result

    def submit(self, upload_ids: list[str], target: str) -> list[str]:
        if target not in TARGETS:
            raise ValueError("未知目标格式")
        if not upload_ids:
            raise ValueError("没有待转换文件")
        if len(upload_ids) > MAX_FILES_PER_JOB:
            raise ValueError(f"一次最多处理 {MAX_FILES_PER_JOB} 个文件")

        # 预检放到工作线程里做：HTTP 提交立刻拿到 job_id，不会被大 PDF 卡住
        ids: list[str] = []
        for upload_id in upload_ids:
            upload = self._get_upload(upload_id)
            with self._lock:
                job = Job(
                    id=uuid.uuid4().hex,
                    upload_id=upload.id,
                    name=upload.name,
                    source=upload.path,
                    target=target,
                    output_dir=self.output_dir,
                    report={"kept": [], "lost": [], "warnings": [], "fidelity": None},
                )
                self.jobs[job.id] = job
                ids.append(job.id)
            self._executor.submit(self._run_job, job)
        return ids

    def cancel_job(self, job_id: str) -> dict:
        """取消排队中或运行中的任务；运行中的任务会在下一个检查点停下。"""
        with self._lock:
            job = self.jobs.get(job_id)
            if job is None:
                raise ValueError("任务不存在")
            if job.status in {"done", "failed", "skipped", "cancelled"}:
                return {"ok": True, "status": job.status}
            job.cancel_requested = True
            if job.status == "queued":
                job.status = "cancelled"
                job.progress = 100
                job.finished_at = time.time()
                return {"ok": True, "status": "cancelled"}
            return {"ok": True, "status": "cancelling"}

    def get_job(self, job_id: str) -> dict | None:
        with self._lock:
            job = self.jobs.get(job_id)
            return job.as_dict() if job else None

    def list_jobs(self) -> list[dict]:
        with self._lock:
            jobs = sorted(self.jobs.values(), key=lambda item: item.created_at, reverse=True)
            return [job.as_dict() for job in jobs[:100]]

    def delete_job(self, job_id: str, delete_output: bool = False) -> bool:
        """删除一条任务记录；默认保留已生成的产物文件。"""
        with self._lock:
            job = self.jobs.get(job_id)
            if job is None:
                return False
            if job.status in {"queued", "running"}:
                raise ValueError("任务还在进行中，请先取消再移除")
            self.jobs.pop(job_id, None)
        if delete_output and job.output is not None:
            stem = job.output.stem
            media = job.output.with_name(f"{stem}_media")
            archive = job.output.with_name(f"{stem}.zip")
            for target in (job.output, archive):
                try:
                    target.unlink(missing_ok=True)
                except OSError:
                    pass
            if media.is_dir():
                shutil.rmtree(media, ignore_errors=True)
        self._drop_upload_if_orphan(job.upload_id)
        return True

    def delete_upload(self, upload_id: str) -> bool:
        """删除未被运行中任务使用的上传副本（界面移除待转文件时调用）。"""
        with self._lock:
            if any(
                job.upload_id == upload_id and job.status in {"queued", "running"}
                for job in self.jobs.values()
            ):
                raise ValueError("这个文件正在转换，请先取消任务")
            upload = self.uploads.pop(upload_id, None)
            self._pdf_cache.pop(upload_id, None)
            self._pdf_events.pop(upload_id, None)
        if upload is None:
            return False
        try:
            upload.path.unlink(missing_ok=True)
        except OSError:
            pass
        return True

    def clear_uploads(self) -> int:
        with self._lock:
            candidates = [
                upload_id
                for upload_id in self.uploads
                if not any(
                    job.upload_id == upload_id and job.status in {"queued", "running"}
                    for job in self.jobs.values()
                )
            ]
        removed = 0
        for upload_id in candidates:
            try:
                if self.delete_upload(upload_id):
                    removed += 1
            except ValueError:
                continue
        return removed

    def _drop_upload_if_orphan(self, upload_id: str) -> None:
        with self._lock:
            if any(job.upload_id == upload_id for job in self.jobs.values()):
                return
            upload = self.uploads.pop(upload_id, None)
            self._pdf_cache.pop(upload_id, None)
            self._pdf_events.pop(upload_id, None)
        if upload is not None:
            try:
                upload.path.unlink(missing_ok=True)
            except OSError:
                pass

    def _prune(self, keep: int = 200, upload_ttl_s: float = 6 * 3600) -> None:
        """记录只保留最近的，避免长时间运行把内存和临时目录撑爆。"""
        finished = {"done", "failed", "skipped", "cancelled"}
        victims: list[Job] = []
        with self._lock:
            excess = len(self.jobs) - keep
            if excess > 0:
                candidates = sorted(
                    (job for job in self.jobs.values() if job.status in finished),
                    key=lambda item: item.created_at,
                )
                victims = candidates[:excess]
                for job in victims:
                    self.jobs.pop(job.id, None)
            referenced = {job.upload_id for job in self.jobs.values()}
            pruned_uploads = {job.upload_id for job in victims}
            stale_uploads = [
                upload
                for upload_id, upload in self.uploads.items()
                if upload_id not in referenced
                and (
                    upload_id in pruned_uploads
                    or time.time() - upload.created_at > upload_ttl_s
                )
            ]
            for upload in stale_uploads:
                self.uploads.pop(upload.id, None)
                self._pdf_cache.pop(upload.id, None)
                self._pdf_events.pop(upload.id, None)
        for upload in stale_uploads:
            try:
                upload.path.unlink(missing_ok=True)
            except OSError:
                pass

    def job_output(self, job_id: str) -> Path | None:
        with self._lock:
            job = self.jobs.get(job_id)
            if not job or not job.output or not job.output.is_file():
                return None
            return job.output

    def job_download(self, job_id: str) -> tuple[Path, str]:
        """下载入口：Markdown 带图片时打成 zip，其余直接给产物。"""
        with self._lock:
            job = self.jobs.get(job_id)
        if not job or not job.output or not job.output.is_file():
            raise ValueError("产物不存在或尚未完成")
        media = job.output.with_name(f"{job.output.stem}_media")
        if job.output.suffix.lower() != ".md" or not media.is_dir():
            return job.output, job.output.name
        with self._lock:
            if job.archive and job.archive.is_file():
                return job.archive, job.archive.name
        archive = job.output.parent / f"{job.output.stem}.zip"
        index = 1
        while archive.exists():
            archive = job.output.parent / f"{job.output.stem}_{index}.zip"
            index += 1
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as handle:
            handle.write(job.output, job.output.name)
            for item in sorted(media.rglob("*")):
                if item.is_file():
                    handle.write(item, f"{media.name}/{item.relative_to(media).as_posix()}")
        with self._lock:
            job.archive = archive
        return archive, archive.name

    def _get_upload(self, upload_id: str) -> Upload:
        with self._lock:
            upload = self.uploads.get(upload_id)
        if not upload:
            raise ValueError("上传记录不存在，请重新添加文件")
        return upload

    def _schedule_inspect(self, upload: Upload) -> threading.Event:
        """上传后立刻在后台预热 PDF 预检，别等用户点开目标格式才算。"""
        with self._lock:
            event = self._pdf_events.get(upload.id)
            if event is not None:
                return event
            event = threading.Event()
            self._pdf_events[upload.id] = event
        if upload.path.suffix.lower() == ".pdf":
            self._inspect_pool.submit(self._inspect_worker, upload, event)
        else:
            event.set()
        return event

    def _inspect_worker(self, upload: Upload, event: threading.Event) -> None:
        try:
            info = inspect_pdf(upload.path)
        except Exception as exc:
            info = {
                "pages": 0,
                "characters": 0,
                "textual": False,
                "scanned": False,
                "encrypted": False,
                "error": f"预检失败：{exc}",
            }
        with self._lock:
            self._pdf_cache[upload.id] = info
        event.set()

    def _inspect(self, upload: Upload, blocking: bool = True) -> dict | None:
        """预检页数/文字层只算一次；blocking=False 时未算完返回 None。"""
        with self._lock:
            cached = self._pdf_cache.get(upload.id)
        if cached is not None:
            return cached
        if upload.path.suffix.lower() != ".pdf":
            return inspect_pdf(upload.path)
        event = self._schedule_inspect(upload)
        if not blocking:
            return None
        event.wait(timeout=300)
        with self._lock:
            cached = self._pdf_cache.get(upload.id)
        if cached is None:
            cached = inspect_pdf(upload.path)
            with self._lock:
                self._pdf_cache[upload.id] = cached
        return cached

    def _run_job(self, job: Job) -> None:
        with self._lock:
            if job.cancel_requested:
                job.status = "cancelled"
                job.progress = 100
                job.finished_at = time.time()
                return
            job.status = "running"
            job.progress = 10
            job.started_at = time.time()
        try:
            preflight = self.preflight(job.upload_id, job.target)
            if not preflight["can_convert"]:
                with self._lock:
                    job.status = "skipped"
                    job.progress = 100
                    job.finished_at = time.time()
                    job.error = "；".join(preflight["warnings"]) or "当前方向不可转换"
                    job.report["warnings"] = list(preflight["warnings"])
                    job.report["fidelity"] = preflight["fidelity"]
                return
            with self._lock:
                job.engine = preflight["engine"]
                job.report["warnings"] = list(preflight["warnings"])
                job.report["fidelity"] = preflight["fidelity"]
            output = self._convert(job)
            if job.cancel_requested:
                raise JobCancelled("用户取消")
            if not output.is_file() or output.stat().st_size == 0:
                raise RuntimeError("转换没有生成有效文件（产物为空）")
            with self._lock:
                job.output = output
                job.status = "done"
                job.progress = 100
                job.finished_at = time.time()
                job.report["warnings"].append("转换完成。请打开产物检查表格、公式和页眉页脚。")
        except JobCancelled as exc:
            with self._lock:
                job.status = "cancelled"
                job.progress = 100
                job.finished_at = time.time()
                job.report.setdefault("warnings", []).append(str(exc))
            self._release_reserved(job)
        except Exception as exc:
            cancelled = job.cancel_requested
            with self._lock:
                job.status = "cancelled" if cancelled else "failed"
                job.progress = 100
                if not cancelled:
                    job.error = str(exc)
                job.report.setdefault("warnings", []).append(str(exc))
                job.finished_at = time.time()
            self._release_reserved(job)
        finally:
            self._prune()

    def _release_reserved(self, job: Job) -> None:
        with self._lock:
            reserved = job.reserved
        if reserved is None:
            return
        stem = reserved.stem
        try:
            reserved.unlink(missing_ok=True)
        except OSError:
            pass
        # 失败时连同半截 _media 目录和打包 zip 一起清掉，避免后续同名任务永久跳号
        media = reserved.with_name(f"{stem}_media")
        archive = reserved.with_name(f"{stem}.zip")
        if media.is_dir():
            shutil.rmtree(media, ignore_errors=True)
        try:
            archive.unlink(missing_ok=True)
        except OSError:
            pass

    def _reserve(self, job: Job, stem: str, suffix: str) -> Path:
        path = unique_path(job.output_dir, stem, suffix)
        with self._lock:
            job.reserved = path
        return path

    def _update_progress(self, job: Job, percent: float) -> None:
        with self._lock:
            job.progress = max(job.progress, min(95, int(percent)))

    @staticmethod
    def _raise_if_cancelled(job: Job) -> None:
        if job.cancel_requested:
            raise JobCancelled("用户取消")

    @staticmethod
    def _cleanup_stale_temp(max_age_s: float = 3 * 24 * 3600) -> None:
        """清掉上次崩溃留下的临时目录；只动三天前、名字可识别的。"""
        try:
            root = Path(tempfile.gettempdir())
            now = time.time()
            for entry in root.iterdir():
                if not entry.name.startswith(("formatkit-", "soffice-", "fk-")):
                    continue
                try:
                    if now - entry.stat().st_mtime <= max_age_s:
                        continue
                    if entry.is_dir():
                        shutil.rmtree(entry, ignore_errors=True)
                    else:
                        entry.unlink(missing_ok=True)
                except OSError:
                    continue
        except OSError:
            pass

    def _story_progress(self, job: Job):
        """排版页数 → 任务进度，替代 30→100 的假进度；取消时在页边界立刻中断。"""
        def report(pages: int) -> None:
            if job.cancel_requested:
                raise JobCancelled("用户取消")
            with self._lock:
                job.progress = min(95, 45 + pages)
        return report

    def _convert(self, job: Job) -> Path:
        source_ext = job.source.suffix.lower()
        extension = TARGETS[job.target]
        output_stem = Path(safe_filename(job.name)).stem or job.source.stem
        if source_ext in {".html", ".htm", ".md", ".markdown"}:
            local_images = _local_image_refs(job.source)
            if local_images:
                with self._lock:
                    job.report.setdefault("warnings", []).append(
                        f"源文件引用了 {len(local_images)} 张本地图片：HTML/Markdown "
                        "转换不会自动打包这些图片，产物里可能缺图。"
                    )
        self._raise_if_cancelled(job)
        with self._lock:
            job.progress = 30

        if source_ext in OFFICE_PDF_EXTS and job.target == "pdf":
            destination = self._reserve(job, output_stem, ".pdf")
            engine_used = ""
            converted = False
            if source_ext not in lightconvert.ODF_EXTS:
                provider = lightconvert.office_provider(source_ext)
                if provider:
                    try:
                        engine_used = lightconvert.office_to_pdf(
                job.source, destination,
                warnings=job.report.setdefault("warnings", []),
            )
                        converted = destination.stat().st_size > 0
                    except Exception:
                        # 本机 Office/WPS 抽风时退回引擎包或内置排版，别让任务直接失败
                        engine_used = ""
                        converted = False
            if not converted:
                if self._soffice_usable():
                    _convert_with_soffice(job.source, destination, self.engines, cancel=lambda: job.cancel_requested)
                    engine_used = "LibreOffice"
                elif source_ext == ".docx" and getattr(self.engines, "mammoth", False):
                    lightconvert.docx_to_pdf_fallback(job.source, destination, progress=self._story_progress(job), warnings=job.report.setdefault("warnings", []))
                    engine_used = "内置排版"
                else:
                    raise RuntimeError("没有可用的 Office/WPS 或 LibreOffice 引擎")
            with self._lock:
                job.engine = engine_used or job.engine
                job.report["kept"] = ["分页、字体、表格、图片和大多数页面布局"]
                job.report["lost"] = ["目标机器缺少字体时的字形替换", "部分交互内容和外部数据"]
                if engine_used == "内置排版":
                    job.report["lost"].append("Word 特有的分页与页边距细节")
            return destination

        if source_ext in {".html", ".htm"} and job.target == "pdf":
            destination = self._reserve(job, output_stem, ".pdf")
            lightconvert.html_to_pdf(job.source, destination, progress=self._story_progress(job), warnings=job.report.setdefault("warnings", []))
            with self._lock:
                job.report["kept"] = ["标题层级", "段落、列表与表格", "图片与代码块"]
                job.report["lost"] = ["网页脚本、动态内容与复杂 CSS 布局"]
            return destination

        if source_ext in {".md", ".markdown"} and job.target == "pdf":
            destination = self._reserve(job, output_stem, ".pdf")
            lightconvert.markdown_to_pdf(job.source, destination, progress=self._story_progress(job), warnings=job.report.setdefault("warnings", []))
            with self._lock:
                job.report["kept"] = ["标题层级", "段落、列表与表格", "代码块"]
                job.report["lost"] = ["自定义主题与复杂 HTML 片段"]
            return destination

        if source_ext == ".txt" and job.target == "pdf":
            destination = self._reserve(job, output_stem, ".pdf")
            lightconvert.text_to_pdf(job.source, destination, progress=self._story_progress(job), warnings=job.report.setdefault("warnings", []))
            with self._lock:
                job.report["kept"] = ["逐行文字与空行分段"]
                job.report["lost"] = ["复杂的制表符对齐"]
            return destination

        if source_ext in IMAGE_EXTS and job.target == "pdf":
            destination = self._reserve(job, output_stem, ".pdf")
            pages = _copy_image_to_pdf(job.source, destination)
            with self._lock:
                job.report["kept"] = ["图片外观", "图片分辨率", "透明区域的白色背景"]
                job.report["lost"] = ["可搜索文字层（本版本不做 OCR）"]
                if pages > 1:
                    job.report["warnings"].append(
                        f"这是多帧图片，已按 {pages} 帧写入 {pages} 页 PDF。"
                    )
            return destination

        if source_ext == ".pdf" and job.target == "md":
            destination = self._reserve(job, output_stem, ".md")
            media = destination.with_name(f"{destination.stem}_media")
            upgraded = _pdf_to_markdown(job.source, destination, media)
            if not upgraded:
                text = _pdf_text(job.source, markdown=True)
                destination.write_text(text + "\n", encoding="utf-8")
            if media.is_dir():
                with self._lock:
                    job.report["warnings"].append(
                        "产物含图片：下载时会打成一个 zip，解压后 Markdown 与 _media 必须放在同一目录。"
                    )
            with self._lock:
                job.report["kept"] = (
                    ["标题层级", "列表", "表格", "插图（导出到 _media 目录）", "页序"]
                    if upgraded
                    else ["可搜索文字", "页序"]
                )
                job.report["lost"] = ["复杂分栏的阅读顺序", "页眉页脚的精确定位"]
            return destination

        if source_ext == ".pdf" and job.target == "txt":
            destination = self._reserve(job, output_stem, ".txt")
            text = _pdf_text(job.source)
            destination.write_text(text + "\n", encoding="utf-8")
            with self._lock:
                job.report["kept"] = ["可搜索文字", "页序"]
                job.report["lost"] = ["复杂表格视觉结构", "分栏、页眉页脚和精确排版"]
            return destination

        if source_ext == ".pdf" and job.target == "xlsx":
            destination = self._reserve(job, output_stem, ".xlsx")
            stats = _pdf_to_excel(job.source, destination)
            with self._lock:
                job.report["kept"] = (
                    [f"{stats['tables']} 个表格按页写入独立工作表"]
                    if stats["tables"]
                    else ["没有检测到表格，已按页导出文字"]
                )
                job.report["lost"] = ["合并单元格、跨页表格的行列合并关系"]
                job.report["warnings"].append(
                    f"共 {stats['pages']} 页，识别到 {stats['tables']} 个表格，请抽查数值与对齐。"
                )
            return destination

        if source_ext == ".pdf" and job.target == "docx":
            from pdf2docx import Converter

            self._raise_if_cancelled(job)
            destination = self._reserve(job, output_stem, ".docx")
            thread_id = threading.get_ident()
            def _report(ratio: float) -> None:
                self._update_progress(job, 10 + ratio * 85)
                if job.cancel_requested:
                    raise JobCancelled("用户取消")

            _PDF2DOCX_PROGRESS.bind(thread_id, _report)
            try:
                with tempfile.TemporaryDirectory(dir=self.work_root) as temp_dir:
                    temporary = Path(temp_dir) / destination.name
                    converter = Converter(str(job.source))
                    try:
                        converter.convert(str(temporary), **_pdf2docx_options())
                    finally:
                        converter.close()
                    if not temporary.is_file():
                        raise RuntimeError("PDF→Word 未生成产物")
                    shutil.copy2(temporary, destination)
            finally:
                _PDF2DOCX_PROGRESS.unbind(thread_id)
            self._raise_if_cancelled(job)
            with self._lock:
                job.report["kept"] = ["可见文字", "基础段落", "图片和部分表格"]
                job.report["lost"] = ["原始 Word 结构（PDF 中不存在）", "复杂公式与分栏位置的准确性"]
            return destination

        semantic = {
            (".docx", "md"): ("docx", "gfm"),
            (".docx", "html"): ("docx", "html"),
            (".md", "docx"): ("markdown", "docx"),
            (".md", "html"): ("markdown", "html"),
            (".markdown", "docx"): ("markdown", "docx"),
            (".markdown", "html"): ("markdown", "html"),
            (".txt", "docx"): ("plain", "docx"),
            (".txt", "html"): ("plain", "html"),
            (".txt", "md"): ("plain", "gfm"),
            (".html", "md"): ("html", "gfm"),
            (".html", "docx"): ("html", "docx"),
            (".htm", "md"): ("html", "gfm"),
            (".htm", "docx"): ("html", "docx"),
        }
        key = (source_ext, job.target)
        if key in semantic and self.engines.pandoc and source_ext != ".txt":
            source_format, target_format = semantic[key]
            destination = self._reserve(job, output_stem, extension)
            _pandoc_convert(job.source, destination, source_format, target_format, self.engines, cancel=lambda: job.cancel_requested)
            media = destination.with_name(f"{destination.stem}_media")
            if destination.suffix.lower() == ".md" and media.is_dir():
                missing = _relativize_media(destination, media)
                if missing:
                    with self._lock:
                        job.report.setdefault("warnings", []).append(
                            f"有 {len(missing)} 处图片链接无法改为相对路径，请检查产物。"
                        )
            with self._lock:
                job.report["kept"] = ["标题层级", "段落", "列表", "链接", "表格和图片的语义结构"]
                job.report["lost"] = ["复杂分栏、文本框和精确定位的还原一致性"]
            return destination

        light = {
            (".docx", "md"): lightconvert.docx_to_markdown,
            (".docx", "html"): lightconvert.docx_to_html,
            (".md", "docx"): lightconvert.markdown_to_docx,
            (".md", "html"): lightconvert.markdown_to_html,
            (".markdown", "docx"): lightconvert.markdown_to_docx,
            (".markdown", "html"): lightconvert.markdown_to_html,
            (".txt", "docx"): lightconvert.text_to_docx,
            (".txt", "html"): lightconvert.text_to_html,
            (".html", "md"): lightconvert.html_to_markdown,
            (".htm", "md"): lightconvert.html_to_markdown,
            (".html", "docx"): lightconvert.html_to_docx,
            (".htm", "docx"): lightconvert.html_to_docx,
        }
        if key in light:
            destination = self._reserve(job, output_stem, extension)
            light[key](job.source, destination)
            if not destination.is_file() or destination.stat().st_size == 0:
                raise RuntimeError("内置转换没有生成有效产物")
            with self._lock:
                job.engine = "内置转换"
                job.report["kept"] = ["标题层级", "段落", "列表", "表格和图片"]
                job.report["lost"] = ["复杂分栏、文本框和精确排版"]
            return destination

        if key == (".txt", "md"):
            destination = self._reserve(job, output_stem, extension)
            destination.write_text(
                job.source.read_text(encoding="utf-8", errors="replace"),
                encoding="utf-8",
            )
            with self._lock:
                job.engine = "内置转换"
                job.report["kept"] = ["逐行文字内容"]
                job.report["lost"] = []
            return destination

        raise RuntimeError(f"转换路由未实现：{source_ext} → {job.target}")
