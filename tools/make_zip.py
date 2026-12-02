"""用 zipfile 打包，保证中文文件名带 UTF-8 标记。

bsdtar / Compress-Archive 写出的 zip 有时不给非 ASCII 文件名设置 0x800 标记，
Windows 资源管理器会按本地代码页解码，中文就会变成乱码。Python 的 zipfile
会正确编码并设置标记，所以发布包统一走这里。
"""

from __future__ import annotations

import os
import sys
import zipfile
from pathlib import Path


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print("usage: make_zip.py <folder> <output.zip> [level]")
        return 2
    folder = Path(argv[1]).resolve()
    output = Path(argv[2]).resolve()
    level = int(argv[3]) if len(argv) > 3 else 6
    if not folder.is_dir():
        print(f"folder not found: {folder}")
        return 1
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        output.unlink()

    base = folder.parent
    count = 0
    with zipfile.ZipFile(
        output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=level, allowZip64=True
    ) as archive:
        for root, _dirs, files in os.walk(folder):
            for name in files:
                full = Path(root) / name
                archive.write(full, full.relative_to(base).as_posix())
                count += 1
    size_mb = output.stat().st_size / 1024 / 1024
    print(f"zipped {count} files -> {output.name} ({size_mb:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))