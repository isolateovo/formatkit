"""启动打包产物，校验引擎可用性，可选跑一轮 QA 矩阵。

发布流水线用它当门禁：打包成功不等于包能用。
"""

from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys


try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
import tempfile
import time
import urllib.request

BUILTIN_ENGINES = ("pdf2docx", "pymupdf", "pymupdf4llm", "openpyxl", "pillow")


def request_status(base: str, token: str) -> dict:
    request = urllib.request.Request(base + "/api/status", headers={"X-FormatKit-Token": token})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", required=True)
    parser.add_argument("--port", type=int, default=8791)
    parser.add_argument("--token", default="smoke")
    parser.add_argument("--qa", action="store_true", help="再跑一轮 tools/qa_matrix.py")
    parser.add_argument("--expect", default=",".join(BUILTIN_ENGINES))
    args = parser.parse_args()

    exe = pathlib.Path(args.exe).resolve()
    if not exe.is_file():
        print(f"找不到打包产物：{exe}", file=sys.stderr)
        return 1
    expected = [item.strip() for item in args.expect.split(",") if item.strip()]

    out_path = pathlib.Path(tempfile.gettempdir()) / "fk-smoke-stdout.log"
    err_path = pathlib.Path(tempfile.gettempdir()) / "fk-smoke-stderr.log"
    out_handle = out_path.open("w", encoding="utf-8", errors="replace")
    err_handle = err_path.open("w", encoding="utf-8", errors="replace")
    process = subprocess.Popen(
        [str(exe), "--no-browser", "--port", str(args.port), "--token", args.token],
        cwd=str(exe.parent),
        stdout=out_handle,
        stderr=err_handle,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    base = f"http://127.0.0.1:{args.port}"
    ready = False
    failure = ""
    try:
        deadline = time.time() + 180
        while time.time() < deadline:
            if process.poll() is not None:
                failure = f"进程提前退出（code {process.returncode}）"
                break
            try:
                status = request_status(base, args.token)
                ready = True
                break
            except Exception:
                time.sleep(0.5)
        if not ready:
            print(f"启动失败：{failure or '180 秒内没有响应'}", file=sys.stderr)
            print(f"进程 pid={process.pid} poll={process.poll()}", file=sys.stderr)
            for label, path in (("stdout", out_path), ("stderr", err_path)):
                try:
                    tail = path.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-20:]
                except OSError:
                    tail = []
                print(f"--- {label} ---", file=sys.stderr)
                print("\n".join(tail) or "(empty)", file=sys.stderr)
            startup_log = pathlib.Path(tempfile.gettempdir()) / "FormatKit-startup.log"
            if startup_log.is_file():
                print("--- startup log ---", file=sys.stderr)
                print(startup_log.read_text(encoding="utf-8", errors="replace")[-2000:], file=sys.stderr)
            return 1

        engines = {item["id"]: item for item in status.get("engines", [])}
        print(f"版本 {status.get('version')}，引擎 {len(engines)} 个")
        missing = [item for item in expected if not engines.get(item, {}).get("available")]
        if missing:
            print("引擎不可用：" + "、".join(missing), file=sys.stderr)
            return 1
        print("引擎检查通过：" + "、".join(expected))

        if args.qa:
            workdir = tempfile.mkdtemp(prefix="fk-smoke-")
            matrix = pathlib.Path(__file__).with_name("qa_matrix.py")
            completed = subprocess.run(
                [sys.executable, str(matrix), base, args.token, workdir],
                cwd=str(pathlib.Path(__file__).resolve().parent.parent),
            )
            if completed.returncode != 0:
                print("QA 矩阵失败", file=sys.stderr)
                return 1
            print("QA 矩阵通过")
        return 0
    finally:
        out_handle.close()
        err_handle.close()
        if process.poll() is None:
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                capture_output=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        try:
            process.wait(timeout=10)
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())