from __future__ import annotations

import importlib.util
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path


def bundle_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


VC_RUNTIME_DLLS = (
    "msvcp140.dll",
    "msvcp140_1.dll",
    "msvcp140_2.dll",
    "vcruntime140.dll",
    "vcruntime140_1.dll",
)


def _bundled_soffice_runtime_ready(soffice: str | None) -> bool:
    if not soffice:
        return False
    executable = Path(soffice).resolve()
    bundled_root = (bundle_root() / "engines").resolve()
    if not executable.is_relative_to(bundled_root):
        return True
    return all((executable.parent / name).is_file() for name in VC_RUNTIME_DLLS)


def _which_or_paths(command: str, candidates: list[Path]) -> str | None:
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate.resolve())
    found = shutil.which(command)
    if found:
        return str(Path(found).resolve())
    return None


def _find_soffice() -> str | None:
    bundled = bundle_root() / "engines/LibreOffice/program/soffice.exe"
    candidates = [
        bundled,
        Path(r"C:\Program Files\LibreOffice\program\soffice.exe"),
        Path(r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"),
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/LibreOffice/program/soffice.exe",
    ]
    found = _which_or_paths("soffice", candidates)
    if found or os.name != "nt":
        return found

    try:
        import winreg

        views = [winreg.KEY_READ]
        if hasattr(winreg, "KEY_WOW64_64KEY"):
            views.extend([winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
                          winreg.KEY_READ | winreg.KEY_WOW64_32KEY])
        for view in views:
            try:
                with winreg.OpenKey(
                    winreg.HKEY_LOCAL_MACHINE,
                    r"SOFTWARE\LibreOffice\UNO\InstallPath",
                    0,
                    view,
                ) as key:
                    install_path, _ = winreg.QueryValueEx(key, "")
                    candidate = Path(install_path) / "soffice.exe"
                    if candidate.is_file():
                        return str(candidate.resolve())
            except OSError:
                continue
    except ImportError:
        pass
    return None


def _find_pandoc() -> str | None:
    local_app_data = Path(os.environ.get("LOCALAPPDATA", ""))
    bundled = bundle_root() / "engines/Pandoc/pandoc.exe"
    candidates = [
        bundled,
        local_app_data / "Pandoc/pandoc.exe",
        Path(r"C:\Program Files\Pandoc\pandoc.exe"),
        Path.home() / ".local/bin/pandoc",
        Path("/usr/local/bin/pandoc"),
        Path("/opt/homebrew/bin/pandoc"),
    ]
    return _which_or_paths("pandoc", candidates)


def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _office_runtime() -> str:
    """本机可用的 Office/WPS；只查注册表，不启动程序。"""
    try:
        from lightconvert import COM_APPS, office_provider
    except ImportError:
        return ""
    for extension in COM_APPS:
        name = office_provider(extension)
        if name:
            return name
    return ""


@dataclass(frozen=True)
class EngineStatus:
    id: str
    name: str
    available: bool
    tier: str
    detail: str
    pack: str = ""

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "available": self.available,
            "tier": self.tier,
            "detail": self.detail,
            "pack": self.pack,
        }


class Engines:
    """Detects conversion engines; refresh() re-scans after a pack is installed."""

    def __init__(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        """重新探测引擎。装完引擎包后调用，让新能力立刻可用。"""
        self.soffice = _find_soffice()
        self.soffice_runtime_ready = _bundled_soffice_runtime_ready(self.soffice)
        self.pandoc = _find_pandoc()
        self.pdf2docx = _has_module("pdf2docx")
        self.pymupdf = _has_module("pymupdf") or _has_module("fitz")
        self.pillow = _has_module("PIL")
        self.python_docx = _has_module("docx")
        self.pymupdf4llm = _has_module("pymupdf4llm")
        self.openpyxl = _has_module("openpyxl")
        self.mammoth = _has_module("mammoth")
        self.markdownify = _has_module("markdownify")
        self.markdown_lib = _has_module("markdown")
        self.bs4 = _has_module("bs4")
        self.office = _office_runtime()

    def has(self, engine_id: str) -> bool:
        return {
            "libreoffice": bool(self.soffice) and self.soffice_runtime_ready,
            "pandoc": bool(self.pandoc),
            "pdf2docx": self.pdf2docx,
            "pymupdf": self.pymupdf,
            "pillow": self.pillow,
            "python-docx": self.python_docx,
        }.get(engine_id, False)

    def statuses(self) -> list[dict]:
        bundled_root = (bundle_root() / "engines").resolve()
        lo_bundled = bool(
            self.soffice
            and Path(self.soffice).resolve().is_relative_to(bundled_root)
        )
        pandoc_bundled = bool(
            self.pandoc
            and Path(self.pandoc).resolve().is_relative_to(bundled_root)
        )
        items = [
            EngineStatus(
                "office",
                "Office/WPS",
                bool(getattr(self, "office", "")),
                "本机程序",
                (
                    f"检测到 {self.office}，Office→PDF 免安装直接可用"
                    if getattr(self, "office", "")
                    else "本机没有 Office/WPS，Office→PDF 会使用内置排版或增强引擎"
                ),
            ),
            EngineStatus(
                "libreoffice",
                "LibreOffice",
                bool(self.soffice) and self.soffice_runtime_ready,
                "随包引擎" if lo_bundled else "增强引擎",
                (
                    "已随包携带，Office→PDF 可直接使用"
                    if lo_bundled
                    else self.soffice or "未找到，Office→PDF 不可用"
                )
                if self.soffice_runtime_ready
                else (
                    "LibreOffice 缺少 VC++ x64 运行库，请使用最新完整包"
                ),
                pack="libreoffice",
            ),
            EngineStatus(
                "pandoc",
                "Pandoc",
                bool(self.pandoc),
                "随包引擎" if pandoc_bundled else "增强引擎",
                (
                    "已随包携带，Markdown/DOCX/HTML 转换可直接使用"
                    if pandoc_bundled
                    else self.pandoc or "未找到，Markdown/DOCX/HTML 转换不可用"
                ),
                pack="pandoc",
            ),
            EngineStatus(
                "pdf2docx",
                "PDF→Word",
                self.pdf2docx,
                "内置引擎",
                "PDF 版面重建可用" if self.pdf2docx else "未安装 pdf2docx",
            ),
            EngineStatus(
                "pymupdf",
                "PDF 阅读",
                self.pymupdf,
                "内置引擎",
                "PDF 预检、文字与图片提取可用" if self.pymupdf else "未安装 PyMuPDF",
            ),
            EngineStatus(
                "pymupdf4llm",
                "PDF→Markdown",
                getattr(self, "pymupdf4llm", False),
                "内置引擎",
                "带标题层级与表格的 Markdown 可用"
                if getattr(self, "pymupdf4llm", False)
                else "未安装 pymupdf4llm",
            ),
            EngineStatus(
                "openpyxl",
                "PDF→Excel",
                getattr(self, "openpyxl", False),
                "内置引擎",
                "表格抽取写入 Excel 可用"
                if getattr(self, "openpyxl", False)
                else "未安装 openpyxl",
            ),
            EngineStatus(
                "pillow",
                "图片处理",
                self.pillow,
                "内置引擎",
                "图片→PDF 可用" if self.pillow else "未安装 Pillow",
            ),
        ]
        return [item.as_dict() for item in items]

    def signature(self) -> str:
        parts = [
            self.soffice or "",
            str(self.soffice_runtime_ready),
            self.pandoc or "",
            str(self.pdf2docx),
            str(self.pymupdf),
            str(self.pillow),
        ]
        return "|".join(parts)


def app_web_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS")) / "web"
    return Path(__file__).resolve().parent / "web"
