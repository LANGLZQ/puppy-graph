#!/usr/bin/env python3
"""入口：无参数开 GUI；有参数走 CLI（build/query/path/hotspots/export/stats/demo）。"""
import sys
if __name__ == "__main__":
    if len(sys.argv) > 1:
        from graphcore.cli import main
        raise SystemExit(main(sys.argv[1:]))
    from graphcore.gui import main
    raise SystemExit(main())
