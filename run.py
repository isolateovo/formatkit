import sys
import tempfile
import traceback
from datetime import datetime
from pathlib import Path


def _log_crash() -> None:
    """windowed 模式看不到 stderr；把启动异常写到固定位置，便于用户/CI 排查。"""
    try:
        log = Path(tempfile.gettempdir()) / "FormatKit-startup.log"
        with log.open("a", encoding="utf-8") as handle:
            handle.write(f"\n[{datetime.now().isoformat(timespec='seconds')}]\n")
            handle.write(traceback.format_exc())
    except Exception:
        pass


def main() -> int:
    try:
        from server import main as server_main

        return server_main()
    except SystemExit:
        raise
    except BaseException:
        _log_crash()
        raise


if __name__ == "__main__":
    raise SystemExit(main())
