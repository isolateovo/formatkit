"""增强引擎包：下载、校验、导入、状态。

设计目标：精简包（压缩约 90 MB，解压约 215 MB）解压即用，带走全部 PDF 能力；
Office→PDF 与 Pandoc 语义转换这类体积大的能力，做成可随时补齐的引擎包
（LibreOffice 约 270 MB 下载 / 640 MB 安装，Pandoc 约 41 MB / 230 MB），
用户点一下就好，也可以用离线 zip 导入。完整包（压缩约 400 MB，解压约 1.1 GB）
则把这些引擎直接放在 engines/ 里，安装包管理会自动识别为“已内置”。
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import threading
import uuid
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

import sys


PROGRESS_STEP_BYTES = 4 * 1024 * 1024
MAX_ARCHIVE_BYTES = 1500 * 1024 * 1024
MAX_EXTRACT_BYTES = 4 * 1024 * 1024 * 1024
MAX_SINGLE_MEMBER_BYTES = 2 * 1024 * 1024 * 1024


def bundle_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def engines_root() -> Path:
    return bundle_root() / "engines"


@dataclass(frozen=True)
class PackSpec:
    id: str
    name: str
    archive: str
    folder: str
    marker: str
    size_mb: int
    provides: tuple[str, ...]
    note: str

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "archive": self.archive,
            "folder": self.folder,
            "marker": self.marker,
            "size_mb": self.size_mb,
            "provides": list(self.provides),
            "note": self.note,
        }


PACKS: tuple[PackSpec, ...] = (
    PackSpec(
        id="libreoffice",
        name="Office 高保真引擎",
        archive="engines-libreoffice-win64.zip",
        folder="LibreOffice",
        marker="program/soffice.exe",
        size_mb=640,
        provides=("Word / Excel / PowerPoint / ODF → PDF", "HTML → PDF"),
        note="完整包已内置；精简包可在这里安装，装完立刻生效，不用重启。",
    ),
    PackSpec(
        id="pandoc",
        name="语义转换引擎",
        archive="engines-pandoc-win64.zip",
        folder="Pandoc",
        marker="pandoc.exe",
        size_mb=230,
        provides=("DOCX → Markdown / HTML", "Markdown / TXT / HTML → DOCX / HTML"),
        note="完整包已内置；精简包可在这里安装，用来提高文档互转的保真度。",
    ),
)


def spec_by_id(pack_id: str) -> PackSpec | None:
    return next((item for item in PACKS if item.id == pack_id), None)


def pack_path(spec: PackSpec) -> Path:
    return engines_root() / spec.folder


def is_installed(spec: PackSpec) -> bool:
    return (pack_path(spec) / spec.marker).is_file()


# ---------------------------------------------------------------------------
# 配置：仓库地址决定了“一键下载”的下载源
# ---------------------------------------------------------------------------

CONFIG_NAME = "FormatKit.config.json"


def config_file() -> Path:
    return bundle_root() / CONFIG_NAME


def load_config() -> dict:
    data: dict = {}
    path = config_file()
    if path.is_file():
        try:
            # 兼容 PowerShell 写出的带 BOM JSON，否则 repo 会读成空
            loaded = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict):
                data.update(loaded)
        except (OSError, ValueError):
            pass
    if os.environ.get("FORMATKIT_REPO"):
        data["repo"] = os.environ["FORMATKIT_REPO"]
    if os.environ.get("FORMATKIT_PACK_BASE"):
        data["pack_base"] = os.environ["FORMATKIT_PACK_BASE"]
    return data


def download_base() -> str:
    """引擎包下载根地址；空字符串代表没有可用下载源（仍可离线导入）。"""
    # pack_base 只认环境变量（开发/镜像用）；config 里的值不再生效，
    # 避免一份可写配置就能把下载源整个换掉。
    base = str(os.environ.get("FORMATKIT_PACK_BASE") or "").strip()
    if base:
        return base.rstrip("/")
    config = load_config()
    repo = str(config.get("repo") or "").strip().strip("/")
    if repo and "/" in repo:
        return f"https://github.com/{repo}/releases/latest/download"
    return ""


def pack_download_url(spec: PackSpec) -> str:
    base = download_base()
    if not base:
        return ""
    return f"{base}/{spec.archive}"


def version_string() -> str:
    return str(load_config().get("version") or "0.2.1")


# ---------------------------------------------------------------------------
# 安装：离线 zip 导入与在线下载共用同一条落地路径
# ---------------------------------------------------------------------------


class PackError(RuntimeError):
    pass


def _safe_members(archive: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    members = archive.infolist()
    total = 0
    for member in members:
        name = member.filename.replace("\\", "/")
        if name.startswith("/") or ".." in Path(name).parts or ":" in name.split("/")[0]:
            raise PackError("压缩包内含有不安全的路径，已拒绝安装")
        if member.file_size > MAX_SINGLE_MEMBER_BYTES:
            raise PackError("压缩包内单个文件超过 2 GB，已拒绝安装")
        total += member.file_size
        if total > MAX_EXTRACT_BYTES:
            raise PackError("解压后总体积超过 4 GB，已拒绝安装（防 zip bomb）")
    return members


# ---------------------------------------------------------------------------
# 供应链完整性：发布页附 SHA256SUMS-engines.txt，下载后比对
# ---------------------------------------------------------------------------


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def checksums_url() -> str:
    base = download_base()
    return f"{base}/SHA256SUMS-engines.txt" if base else ""


def _fetch_checksums(timeout: float = 20.0) -> dict[str, str]:
    url = checksums_url()
    if not url:
        return {}
    import urllib.request

    try:
        request = urllib.request.Request(
            url, headers={"User-Agent": f"FormatKit/{version_string()}"}
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            text = response.read().decode("utf-8", "replace")
    except Exception:
        return {}
    table: dict[str, str] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and len(parts[0]) == 64:
            table[parts[-1].lstrip("*")] = parts[0].lower()
    return table


def verify_archive(
    archive_path: Path, archive_name: str, require_manifest: bool = False
) -> tuple[bool, str]:
    """返回 (是否可信, 说明)。

    在线下载必须带校验清单；本地导入的包由用户自己负责，缺清单时放行并提示。
    """
    embedded = load_config().get("engines_sha256")
    expected = ""
    if isinstance(embedded, dict):
        expected = str(embedded.get(archive_name) or "").strip().lower()
    if not expected:
        expected = _fetch_checksums().get(archive_name)
    if not expected:
        if require_manifest:
            return False, "发布页缺少 SHA256SUMS-engines.txt，已拒绝安装（可改用离线导入）"
        return True, "发布页未提供校验清单，已跳过 SHA256 校验"
    actual = _sha256_file(archive_path)
    if actual != expected:
        return False, f"SHA256 不匹配：期望 {expected[:12]}…，实际 {actual[:12]}…"
    return True, "SHA256 校验通过"


def _detect_layout(root: Path, spec: PackSpec) -> Path | None:
    """在解压目录里找到引擎文件夹本体，容忍多套一层目录的打包方式。"""
    direct = root / spec.folder
    if (direct / spec.marker).is_file():
        return direct

    marker_parts = Path(spec.marker).parts
    depth = len(marker_parts) - 1
    for marker_file in root.rglob(marker_parts[-1]):
        if not marker_file.is_file():
            continue
        try:
            relative = marker_file.relative_to(root)
        except ValueError:
            continue
        if len(relative.parts) > 5:
            continue
        parents = marker_file.parents
        if depth >= len(parents):
            # 压缩包把 marker 直接放在根上，层级不够，交给直接匹配处理
            candidate = parents[-1]
        else:
            candidate = parents[depth]
        if candidate.is_dir() and (candidate / spec.marker).is_file():
            return candidate
    return None


_INSTALL_LOCK = threading.Lock()


def install_archive(archive_path: Path) -> dict:
    """把一个引擎 zip 安装到 engines/，失败时回滚旧版本。

    下载和离线导入共用这把锁：同一时间只允许一个安装。
    流程是「旧目录改名备份 → 新目录就位 → 校验 → 删备份」，
    任何一步失败都恢复旧目录，避免更新失败把可用引擎弄没。
    """
    archive_path = Path(archive_path)
    if not archive_path.is_file():
        raise PackError("找不到引擎文件")
    if archive_path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise PackError("引擎包体积异常，已拒绝安装")
    if not _INSTALL_LOCK.acquire(blocking=False):
        raise PackError("另一个引擎包正在安装，请稍候再试")

    try:
        with tempfile.TemporaryDirectory(prefix="formatkit-pack-") as temp_dir:
            temp = Path(temp_dir)
            try:
                with zipfile.ZipFile(archive_path) as archive:
                    _safe_members(archive)
                    archive.extractall(temp)
            except zipfile.BadZipFile as exc:
                raise PackError("这不是有效的 zip 压缩包") from exc

            installed: list[dict] = []
            for spec in PACKS:
                source = _detect_layout(temp, spec)
                if not source:
                    continue
                destination = pack_path(spec)
                destination.parent.mkdir(parents=True, exist_ok=True)
                backup = destination.with_name(
                    f"{destination.name}.bak-{uuid.uuid4().hex[:8]}"
                )
                moved_backup = False
                if destination.exists():
                    destination.rename(backup)
                    moved_backup = True
                try:
                    shutil.move(str(source), str(destination))
                    if not (destination / spec.marker).is_file():
                        raise PackError(f"{spec.name} 安装后缺少关键文件，已回滚")
                except Exception:
                    shutil.rmtree(destination, ignore_errors=True)
                    if moved_backup:
                        backup.rename(destination)
                    raise
                if moved_backup:
                    shutil.rmtree(backup, ignore_errors=True)
                installed.append(spec.as_dict())
            if not installed:
                raise PackError("压缩包里没有找到可识别的引擎（LibreOffice / Pandoc）")
    finally:
        _INSTALL_LOCK.release()
    return {"installed": installed}


# ---------------------------------------------------------------------------
# 在线下载（带进度），供 server.py 在后台线程里调用
# ---------------------------------------------------------------------------


@dataclass
class DownloadState:
    pack_id: str
    status: str = "idle"  # idle | downloading | installing | done | failed
    downloaded: int = 0
    total: int = 0
    error: str = ""
    message: str = ""
    started_at: float = field(default_factory=time.time)

    def as_dict(self) -> dict:
        percent = 0
        if self.total:
            percent = min(99, int(self.downloaded * 100 / self.total))
        elif self.status == "done":
            percent = 100
        return {
            "id": self.pack_id,
            "status": self.status,
            "downloaded": self.downloaded,
            "total": self.total,
            "percent": percent if self.status != "done" else 100,
            "error": self.error,
            "message": self.message,
        }


class PackManager:
    """进程内的下载/安装状态机。所有对外接口都是线程安全的。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._states: dict[str, DownloadState] = {}
        self._threads: dict[str, threading.Thread] = {}
        self.on_change: Callable[[], None] | None = None

    def state(self, pack_id: str) -> DownloadState | None:
        with self._lock:
            return self._states.get(pack_id)

    def statuses(self) -> dict[str, dict]:
        with self._lock:
            return {key: value.as_dict() for key, value in self._states.items()}

    def _set(self, state: DownloadState) -> None:
        with self._lock:
            self._states[state.pack_id] = state
        if self.on_change:
            try:
                self.on_change()
            except Exception:
                pass

    def _progress(self, state: DownloadState, downloaded: int, total: int) -> None:
        with self._lock:
            state.downloaded = downloaded
            state.total = total
        self._set(state)

    def start_download(self, pack_id: str) -> dict:
        spec = spec_by_id(pack_id)
        if not spec:
            raise PackError("未知引擎包")
        if is_installed(spec):
            return {"ok": True, "already": True}
        url = pack_download_url(spec)
        if not url:
            raise PackError("没有配置下载源，请改用离线导入")
        with self._lock:
            existing = self._states.get(pack_id)
            if existing and existing.status in {"downloading", "installing"}:
                return {"ok": True, "already": True}
            state = DownloadState(pack_id=pack_id, status="downloading", message="正在连接下载源…")
            self._states[pack_id] = state
        thread = threading.Thread(
            target=self._download_worker,
            args=(spec, url, state),
            name=f"pack-{pack_id}",
            daemon=True,
        )
        with self._lock:
            self._threads[pack_id] = thread
        thread.start()
        return {"ok": True}

    def _download_worker(self, spec: PackSpec, url: str, state: DownloadState) -> None:
        import urllib.error
        import urllib.request

        # 固定 .part 路径：中断后下次从断点续传，不用重下 268MB
        part = Path(tempfile.gettempdir()) / f"formatkit-{spec.id}.zip.part"
        completed = False
        try:
            existing = part.stat().st_size if part.exists() else 0
            headers = {"User-Agent": f"FormatKit/{version_string()}"}
            if existing:
                headers["Range"] = f"bytes={existing}-"
                state.message = f"尝试续传（已有 {existing / 1048576:.0f} MB）…"
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=60) as response:
                parsed = urlparse(response.geturl())
                if parsed.scheme != "https":
                    raise PackError("下载地址不是 HTTPS，已停止")

                if existing and response.status == 206:
                    mode = "ab"
                    downloaded = existing
                    total = existing + int(response.headers.get("Content-Length") or 0)
                elif response.status == 200:
                    mode = "wb"
                    downloaded = 0
                    total = int(response.headers.get("Content-Length") or 0)
                else:
                    raise PackError(f"下载响应异常：HTTP {response.status}")
                if total > MAX_ARCHIVE_BYTES:
                    raise PackError("引擎包体积异常，已停止下载")

                state.message = "正在下载…"
                self._progress(state, downloaded, total)
                with part.open(mode) as handle:
                    while chunk := response.read(1024 * 1024):
                        handle.write(chunk)
                        downloaded += len(chunk)
                        if downloaded > MAX_ARCHIVE_BYTES:
                            raise PackError("引擎包体积异常，已停止下载")
                        if downloaded - state.downloaded >= PROGRESS_STEP_BYTES:
                            self._progress(state, downloaded, total)
                self._progress(state, downloaded, total or downloaded)
            completed = True

            trusted, reason = verify_archive(part, spec.archive, require_manifest=True)
            if not trusted:
                raise PackError(reason)
            checksum_note = reason

            state.status = "installing"
            state.message = "正在解压安装…"
            self._set(state)
            install_archive(part)
            state.status = "done"
            state.message = f"安装完成（{checksum_note}）"
            state.downloaded = state.total = 0
            self._set(state)
        except Exception as exc:  # noqa: BLE001 - 状态要回显给界面
            if state.status != "done":
                state.status = "failed"
                state.error = str(exc)
                state.message = (
                    "下载/安装失败，可重试（已保留断点）"
                    if not completed
                    else "安装失败"
                )
                self._set(state)
        finally:
            if completed:
                part.unlink(missing_ok=True)

    def import_archive(self, archive_path: Path) -> dict:
        result = install_archive(archive_path)
        for item in result["installed"]:
            spec = spec_by_id(item["id"])
            if spec:
                with self._lock:
                    self._states[spec.id] = DownloadState(
                        pack_id=spec.id, status="done", message="已从本地压缩包导入"
                    )
        if self.on_change:
            try:
                self.on_change()
            except Exception:
                pass
        return result

    def start_import(self, archive_path: Path, display_name: str = "") -> dict:
        """后台导入本地 zip：大包解压要几分钟，不能占住 HTTP 线程。"""
        with self._lock:
            existing = self._states.get("__import__")
            if existing and existing.status in {"downloading", "installing"}:
                raise PackError("已有引擎包正在安装，请稍候再看进度")
            state = DownloadState(
                pack_id="__import__",
                status="installing",
                message=f"正在导入 {display_name or '引擎包'}…",
            )
            self._states["__import__"] = state
        thread = threading.Thread(
            target=self._import_worker, args=(archive_path, state), name="pack-import", daemon=True
        )
        thread.start()
        return {"ok": True}

    def _import_worker(self, archive_path: Path, state: DownloadState) -> None:
        try:
            result = install_archive(archive_path)
            installed_ids = {item["id"] for item in result["installed"]}
            state.status = "done"
            state.message = "导入完成：" + "、".join(sorted(installed_ids))
            self._set(state)
            for pack_id in installed_ids:
                with self._lock:
                    self._states[pack_id] = DownloadState(
                        pack_id=pack_id, status="done", message="已从本地压缩包导入"
                    )
        except Exception as exc:  # noqa: BLE001 - 状态回显给界面
            state.status = "failed"
            state.error = str(exc)
            state.message = "导入失败"
            self._set(state)
        finally:
            archive_path.unlink(missing_ok=True)
            if self.on_change:
                try:
                    self.on_change()
                except Exception:
                    pass