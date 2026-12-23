#!/usr/bin/env python3
import subprocess, sys
cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile", "--windowed",
       "--name", "puppy-graph", "--collect-all", "graphcore", "puppy_graph.py"]
print("Running:", " ".join(cmd)); raise SystemExit(subprocess.call(cmd))
