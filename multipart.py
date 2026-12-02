"""流式 multipart/form-data 解析。

`cgi` 模块在 Python 3.13 已被移除，而且 FieldStorage 会把整段请求读进内存。
这里按块扫描 boundary，文件部分直接落临时文件，内存占用与文件大小无关。
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Iterator

CHUNK = 64 * 1024
MAX_HEADER_BYTES = 64 * 1024
MAX_FIELD_BYTES = 1024 * 1024


class MultipartError(ValueError):
    pass


@dataclass
class Part:
    name: str
    filename: str
    path: Path | None = None
    data: bytes = b""
    size: int = 0

    def open(self):
        if self.path is None:
            raise MultipartError("该字段不是文件")
        return self.path.open("rb")


def _boundary(content_type: str) -> bytes:
    for chunk in (content_type or "").split(";"):
        chunk = chunk.strip()
        if chunk.lower().startswith("boundary="):
            value = chunk.split("=", 1)[1].strip()
            if value.startswith('"') and value.endswith('"'):
                value = value[1:-1]
            if not value:
                break
            if len(value) > 70:
                raise MultipartError("multipart boundary 超过 RFC 上限 70 字符")
            return value.encode("latin-1")
    raise MultipartError("缺少 multipart boundary")


def _headers(block: bytes) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in block.decode("utf-8", "replace").split("\r\n"):
        if ":" in line:
            key, value = line.split(":", 1)
            result[key.strip().lower()] = value.strip()
    return result


def _disposition(headers: dict[str, str]) -> tuple[str, str]:
    raw = headers.get("content-disposition", "")
    name = filename = ""
    for piece in raw.split(";"):
        piece = piece.strip()
        if piece.startswith("name="):
            name = piece.split("=", 1)[1].strip().strip('"')
        elif piece.startswith("filename*="):
            value = piece.split("=", 1)[1].strip()
            # RFC 5987: UTF-8''%E4%B8%AD...
            if "''" in value:
                value = value.split("''", 1)[1]
            try:
                from urllib.parse import unquote

                filename = unquote(value)
            except Exception:
                filename = value
        elif piece.startswith("filename="):
            filename = piece.split("=", 1)[1].strip().strip('"')
    return name, filename


def iter_parts(
    stream: BinaryIO,
    content_type: str,
    content_length: int,
    temp_dir: Path | None = None,
) -> Iterator[Part]:
    boundary = _boundary(content_type)
    delimiter = b"--" + boundary
    keep = len(delimiter) + 16
    state = "preamble"
    buffer = b""
    remaining = content_length
    headers: dict[str, str] = {}
    name = filename = ""
    part_file = None
    part_path: Path | None = None
    part_size = 0
    field_buffer = bytearray()

    def flush(data: bytes, is_file: bool) -> None:
        nonlocal part_size
        if not data:
            return
        part_size += len(data)
        if is_file:
            part_file.write(data)
        else:
            if len(field_buffer) + len(data) > MAX_FIELD_BYTES:
                raise MultipartError(f"表单字段 {name or 'unknown'} 超过 1 MB")
            field_buffer.extend(data)

    try:
        while remaining > 0 and state != "done":
            chunk = stream.read(min(CHUNK, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            buffer += chunk

            while True:
                if state == "preamble":
                    index = buffer.find(delimiter)
                    if index < 0:
                        buffer = buffer[-keep:]
                        break
                    buffer = buffer[index + len(delimiter):]
                    state = "after-delimiter"
                    continue

                if state == "after-delimiter":
                    if buffer.startswith(b"--"):
                        state = "done"
                        break
                    if buffer.startswith(b"\r\n"):
                        buffer = buffer[2:]
                        state = "headers"
                        continue
                    if len(buffer) < 2:
                        break
                    buffer = buffer[2:]
                    state = "headers"
                    continue

                if state == "headers":
                    index = buffer.find(b"\r\n\r\n")
                    if index < 0:
                        if len(buffer) > MAX_HEADER_BYTES:
                            raise MultipartError("分段头过大")
                        break
                    header_block = buffer[:index]
                    buffer = buffer[index + 4:]
                    headers = _headers(header_block)
                    name, filename = _disposition(headers)
                    part_size = 0
                    field_buffer = bytearray()
                    part_file = None
                    part_path = None
                    if filename:
                        handle = tempfile.NamedTemporaryFile(
                            prefix="fk-part-", suffix=".upload", dir=temp_dir, delete=False
                        )
                        part_path = Path(handle.name)
                        part_file = handle
                    state = "body"
                    continue

                if state == "body":
                    # 必须匹配「CRLF + boundary」：文件内容里单独出现 --boundary 不应截断
                    marker = b"\r\n" + delimiter
                    index = buffer.find(marker)
                    if index < 0:
                        keepable = max(0, len(buffer) - keep)
                        if keepable:
                            flush(buffer[:keepable], part_file is not None)
                            buffer = buffer[keepable:]
                        break
                    data = buffer[:index]
                    flush(data, part_file is not None)
                    if part_file is not None:
                        part_file.close()
                        part_file = None
                    yielded_path = part_path
                    yielded_size = part_size
                    yielded_field = bytes(field_buffer)
                    # 所有权转移给调用方；生成器被提前关闭时不再删它
                    part_path = None
                    part_size = 0
                    field_buffer = bytearray()
                    buffer = buffer[index + len(marker):]
                    state = "after-delimiter"
                    yield Part(
                        name=name,
                        filename=filename,
                        path=yielded_path,
                        data=yielded_field,
                        size=yielded_size,
                    )
                    continue

                break

        if state not in {"done", "after-delimiter"}:
            raise MultipartError("multipart 请求不完整")
    finally:
        # 中途异常 / 调用方提前关闭生成器时，别把半截临时文件留在 %TEMP%
        if part_file is not None:
            try:
                part_file.close()
            except OSError:
                pass
        if part_path is not None:
            try:
                part_path.unlink(missing_ok=True)
            except OSError:
                pass
