from __future__ import annotations

import argparse
import hmac
import json
import mimetypes
import os
import re
import secrets
import subprocess
import sys
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

from core import ConversionService, MAX_FILES_PER_JOB, TARGETS
from engines import app_web_dir, bundle_root
from multipart import MultipartError, iter_parts
from packs import (
    PACKS,
    PackError,
    PackManager,
    download_base,
    is_installed,
    load_config,
    pack_download_url,
    version_string,
)


MAX_REQUEST_BYTES = 500 * 1024 * 1024
MAX_JSON_BYTES = 1024 * 1024
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
    "/favicon.ico": ("favicon.ico", "image/x-icon"),
    "/icon.png": ("icon.png", "image/png"),
}


class FormatKitServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        address: tuple[str, int],
        service: ConversionService,
        token: str,
        web_dir: Path,
    ) -> None:
        super().__init__(address, FormatKitHandler)
        self.service = service
        self.token = token
        self.web_dir = web_dir.resolve()
        self.shutdown_requested = threading.Event()
        self.packs = PackManager()
        self.packs.on_change = self._refresh_engines

    def _refresh_engines(self) -> None:
        self.service.refresh_engines()


class FormatKitHandler(BaseHTTPRequestHandler):
    server: FormatKitServer
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:
        if sys.stderr is None:
            return
        # 下载链接带 token，日志里必须打码
        message = re.sub(r"(token=)[^&\s\"]+", r"\1***", fmt % args)
        sys.stderr.write("[FormatKit] " + message + "\n")

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path in STATIC_FILES:
            self._serve_static(parsed.path)
            return
        if parsed.path == "/api/status":
            if not self._authorized():
                self._json({"error": "访问令牌无效"}, HTTPStatus.UNAUTHORIZED)
                return
            self._json({
                "name": "FormatKit",
                "version": version_string(),
                "engines": self.server.service.engines.statuses(),
                "targets": [
                    {"id": key, "extension": value}
                    for key, value in TARGETS.items()
                ],
                "output_dir": str(self.server.service.output_dir),
                "max_files": MAX_FILES_PER_JOB,
                "packs": self._packs_payload()["packs"],
                "pack_download_available": bool(download_base()),
                "portable": bool(getattr(sys, "frozen", False)),
            })
            return
        if parsed.path == "/api/packs":
            if not self._authorized():
                self._json({"error": "访问令牌无效"}, HTTPStatus.UNAUTHORIZED)
                return
            self._json(self._packs_payload())
            return
        if parsed.path == "/api/packs/progress":
            if not self._authorized():
                self._json({"error": "访问令牌无效"}, HTTPStatus.UNAUTHORIZED)
                return
            self._json({
                "jobs": self.server.packs.statuses(),
                "engines": self.server.service.engines.statuses(),
            })
            return
        if parsed.path == "/api/jobs":
            if not self._authorized():
                self._json({"error": "访问令牌无效"}, HTTPStatus.UNAUTHORIZED)
                return
            self._json({"jobs": self.server.service.list_jobs()})
            return
        if parsed.path.startswith("/api/download/"):
            query = parse_qs(parsed.query)
            supplied = query.get("token", [""])[0]
            if not hmac.compare_digest(
                supplied.encode("utf-8", "replace"),
                self.server.token.encode("utf-8"),
            ):
                self._json({"error": "下载令牌无效"}, HTTPStatus.UNAUTHORIZED)
                return
            job_id = unquote(parsed.path.rsplit("/", 1)[-1])
            try:
                output, _name = self.server.service.job_download(job_id)
            except (ValueError, FileNotFoundError):
                self._json({"error": "产物不存在或尚未完成"}, HTTPStatus.NOT_FOUND)
                return
            try:
                self._serve_file(output)
            except FileNotFoundError:
                self._json({"error": "产物已被移动或删除"}, HTTPStatus.NOT_FOUND)
            return
        self._json({"error": "页面不存在"}, HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if not self._authorized():
            self._json({"error": "访问令牌无效"}, HTTPStatus.UNAUTHORIZED)
            return

        try:
            if parsed.path == "/api/upload":
                self._handle_upload()
                return
            if parsed.path == "/api/preflight":
                body = self._read_json()
                result = self.server.service.preflight(
                    str(body.get("file_id", "")),
                    str(body.get("target", "")),
                    blocking=False,
                )
                self._json(result)
                return
            if parsed.path == "/api/jobs/delete":
                body = self._read_json()
                removed = self.server.service.delete_job(
                    str(body.get("id", "")), bool(body.get("delete_output", False))
                )
                self._json({"ok": removed})
                return
            if parsed.path == "/api/uploads/delete":
                body = self._read_json()
                removed = self.server.service.delete_upload(str(body.get("id", "")))
                self._json({"ok": removed})
                return
            if parsed.path == "/api/uploads/clear":
                removed = self.server.service.clear_uploads()
                self._json({"ok": True, "removed": removed})
                return
            if parsed.path == "/api/shutdown":
                self._json({"ok": True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            if parsed.path == "/api/jobs/cancel":
                body = self._read_json()
                result = self.server.service.cancel_job(str(body.get("id", "")))
                self._json(result)
                return
            if parsed.path == "/api/jobs":
                body = self._read_json()
                upload_ids = body.get("file_ids", [])
                if not isinstance(upload_ids, list):
                    raise ValueError("file_ids 必须是数组")
                job_ids = self.server.service.submit(
                    [str(item) for item in upload_ids],
                    str(body.get("target", "")),
                )
                self._json({"job_ids": job_ids})
                return
            if parsed.path == "/api/open-output":
                folder = self.server.service.output_dir
                folder.mkdir(parents=True, exist_ok=True)
                if os.name == "nt":
                    os.startfile(str(folder))  # type: ignore[attr-defined]
                elif sys.platform == "darwin":
                    subprocess.Popen(["open", str(folder)])
                else:
                    subprocess.Popen(["xdg-open", str(folder)])
                self._json({"ok": True})
                return
            if parsed.path == "/api/packs/download":
                body = self._read_json()
                pack_id = str(body.get("id", ""))
                result = self.server.packs.start_download(pack_id)
                self._json(result)
                return
            if parsed.path == "/api/packs/import":
                self._handle_pack_import()
                return
            if parsed.path == "/api/shortcut":
                self._create_shortcut()
                return
            self._json({"error": "接口不存在"}, HTTPStatus.NOT_FOUND)
        except PackError as exc:
            self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except ValueError as exc:
            self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self._json({"error": f"操作失败：{exc}"}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def _packs_payload(self) -> dict:
        config = load_config()
        engines = self.server.service.engines
        usable = {
            "libreoffice": bool(engines.soffice) and engines.soffice_runtime_ready,
            "pandoc": bool(engines.pandoc),
        }
        items = []
        for spec in PACKS:
            item = spec.as_dict()
            # 系统里已经装好的引擎也算“可用”，不必再让用户下包
            item["installed"] = is_installed(spec) or usable.get(spec.id, False)
            item["bundled"] = is_installed(spec)
            item["system"] = bool(usable.get(spec.id, False)) and not is_installed(spec)
            url = pack_download_url(spec)
            item["download_url"] = url
            item["can_download"] = bool(url)
            items.append(item)
        return {
            "packs": items,
            "download_available": bool(download_base()),
            "repo": str(config.get("repo") or ""),
            "version": version_string(),
        }

    def _handle_pack_import(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ValueError("上传长度无效") from exc
        if length <= 0 or length > 1500 * 1024 * 1024:
            raise ValueError("引擎包为空或超过 1.5 GB")
        saved: Path | None = None
        display = ""
        try:
            for part in iter_parts(
                self.rfile, self.headers.get("Content-Type", ""), length
            ):
                if not part.filename or part.path is None:
                    continue
                saved = part.path
                display = part.filename
                break
        except MultipartError as exc:
            raise ValueError(f"引擎包解析失败：{exc}") from exc
        if saved is None:
            raise ValueError("没有收到引擎包文件")
        # 解压大包要几分钟：交给后台状态机，HTTP 线程立即返回
        try:
            self.server.packs.start_import(saved, display)
        except Exception:
            saved.unlink(missing_ok=True)
            raise
        # 没有读完整个 body，保持连接会导致下一个请求读到残留字节
        self.close_connection = True
        self._json({
            "ok": True,
            "status": "installing",
            "message": "已在后台导入，进度显示在增强引擎面板",
        })

    def _create_shortcut(self) -> None:
        if os.name != "nt":
            raise ValueError("桌面快捷方式只支持 Windows")
        if getattr(sys, "frozen", False):
            target = Path(sys.executable).resolve()
        else:
            target = bundle_root() / "启动_FormatKit.cmd"
        if not target.exists():
            raise ValueError("找不到程序入口，无法创建快捷方式")

        def ps_quote(value: str) -> str:
            return "'" + str(value).replace("'", "''") + "'"

        icon = self.server.web_dir / "FormatKit.ico"
        icon_value = f"{icon},0" if icon.is_file() else f"{target},0"
        # 桌面路径交给 Windows 自己解析：OneDrive 重定向后仍然落在真实桌面。
        script = (
            "$desktop = [Environment]::GetFolderPath('Desktop');"
            "$ws = New-Object -ComObject WScript.Shell;"
            "$path = Join-Path $desktop 'FormatKit.lnk';"
            f"$s = $ws.CreateShortcut($path);"
            f"$s.TargetPath = {ps_quote(target)};"
            f"$s.WorkingDirectory = {ps_quote(target.parent)};"
            f"$s.IconLocation = {ps_quote(icon_value)};"
            "$s.Save();"
            "Write-Output $path"
        )
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if completed.returncode != 0:
            raise ValueError((completed.stderr or "创建快捷方式失败")[-300:])
        shortcut = (completed.stdout or "").strip().splitlines()
        path = shortcut[-1].strip() if shortcut else ""
        self._json({"ok": True, "path": path or "桌面"})

    def _authorized(self) -> bool:
        origin = self.headers.get("Origin")
        if origin:
            host = self.headers.get("Host", "")
            allowed = {f"http://{host}", f"http://localhost:{self.server.server_port}"}
            if origin not in allowed:
                return False
        host_name = self.headers.get("Host", "").rsplit(":", 1)[0].strip("[]").lower()
        if host_name not in {"127.0.0.1", "localhost", "::1"}:
            return False
        supplied = self.headers.get("X-FormatKit-Token", "")
        return hmac.compare_digest(
            supplied.encode("utf-8", "replace"), self.server.token.encode("utf-8")
        )

    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ValueError("请求长度无效") from exc
        if length <= 0 or length > MAX_JSON_BYTES:
            raise ValueError("请求内容为空或过大")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("请求不是有效 JSON") from exc
        if not isinstance(data, dict):
            raise ValueError("请求正文必须是对象")
        return data

    def _handle_upload(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ValueError("上传长度无效") from exc
        if length <= 0 or length > MAX_REQUEST_BYTES:
            raise ValueError("上传为空或超过 500 MB")
        uploaded = []
        try:
            for part in iter_parts(
                self.rfile, self.headers.get("Content-Type", ""), length
            ):
                if not part.filename or part.path is None:
                    continue
                try:
                    item = self.server.service.add_upload_file(part.filename, part.path)
                finally:
                    part.path.unlink(missing_ok=True)
                uploaded.append(item.as_dict())
        except MultipartError as exc:
            raise ValueError(f"上传解析失败：{exc}") from exc
        if not uploaded:
            raise ValueError("没有收到文件")
        self._json({"files": uploaded})

    def _serve_static(self, route: str) -> None:
        filename, content_type = STATIC_FILES[route]
        path = self.server.web_dir / filename
        if not path.is_file():
            self._json({"error": "界面资源缺失"}, HTTPStatus.NOT_FOUND)
            return
        data = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'",
        )
        self.end_headers()
        self.wfile.write(data)

    def setup(self) -> None:
        super().setup()
        # 客户端发一半 body 就挂起时，rfile.read 不能永久阻塞
        self.connection.settimeout(60)

    def _serve_file(self, path: Path) -> None:
        size = path.stat().st_size
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        fallback = path.name.encode("ascii", errors="replace").decode("ascii").replace('"', "_")

        start, end = 0, size - 1
        partial = False
        range_header = (self.headers.get("Range") or "").strip()
        if range_header:
            match = re.match(r"bytes=(\d*)-(\d*)$", range_header)
            if match:
                first, last = match.group(1), match.group(2)
                if first:
                    start = int(first)
                    end = int(last) if last else size - 1
                elif last:
                    start = max(0, size - int(last))
                    end = size - 1
                else:
                    # "bytes=-" 两端都空，按 RFC 返回 416
                    self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if size == 0 or start >= size or start > end:
                    self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                end = min(end, size - 1)
                partial = True

        length = end - start + 1 if size else 0
        self.send_response(HTTPStatus.PARTIAL_CONTENT if partial else HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header(
            "Content-Disposition",
            f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(path.name)}",
        )
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        with path.open("rb") as handle:
            handle.seek(start)
            remaining = length
            while remaining > 0:
                chunk = handle.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def _json(self, payload: dict, status: HTTPStatus = HTTPStatus.OK) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)


def _safe_print(message: str) -> None:
    """CI/重定向到 cp1252 文件时，直接 print 中文会抛 UnicodeEncodeError。"""
    stream = sys.stdout
    if stream is None:
        return
    try:
        print(message, flush=True)
        return
    except (UnicodeEncodeError, OSError):
        pass
    buffer = getattr(stream, "buffer", None)
    if buffer is None:
        return
    try:
        buffer.write((message + "\n").encode("utf-8", "replace"))
        buffer.flush()
    except OSError:
        pass


def run_server(
    host: str = "127.0.0.1",
    port: int = 0,
    token: str | None = None,
    open_browser: bool = True,
) -> int:
    service = ConversionService()
    token = token or secrets.token_urlsafe(24)
    web_dir = app_web_dir()
    server = FormatKitServer((host, port), service, token, web_dir)
    address = f"http://{host}:{server.server_port}/?token={quote(token)}"
    _safe_print(f"FormatKit 已启动：{address}")
    _safe_print(f"输出目录：{service.output_dir}")
    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(address)).start()
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        service.shutdown()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="FormatKit 本地格式转换工具")
    parser.add_argument("--port", type=int, default=0, help="端口，0 表示自动选择")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    parser.add_argument("--token", default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    return run_server(
        host="127.0.0.1",
        port=args.port,
        token=args.token,
        open_browser=not args.no_browser,
    )


if __name__ == "__main__":
    raise SystemExit(main())
