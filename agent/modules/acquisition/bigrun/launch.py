import json
from pathlib import Path
import sys
import traceback


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--replay-ble":
        import asyncio
        from bigrun.replay_ble import run
        asyncio.run(run(*sys.argv[2:]))
        return
    if len(sys.argv) == 3 and sys.argv[1] == "--self-test":
        try:
            from bigrun.package_check import check
            result = check()
        except Exception:
            result = {"status": "failed", "error": traceback.format_exc()}
        Path(sys.argv[2]).write_text(json.dumps(result, indent=2), encoding="utf-8")
        sys.exit(result["status"] != "passed")
    from bigrun.desktop import main as show
    show()


if __name__ == "__main__":
    main()
