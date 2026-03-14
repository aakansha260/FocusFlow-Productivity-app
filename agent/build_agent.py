#!/usr/bin/env python3
import platform
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
ENTRYPOINT = ROOT / "focusflow_agent.py"
DIST_DIR = ROOT / "dist"
BUILD_DIR = ROOT / "build"
SPEC_FILE = ROOT / "focusflow-agent.spec"


def agent_name():
    system = platform.system().lower()
    if system == "windows":
        return "FocusFlowAgent-win"
    if system == "darwin":
        return "FocusFlowAgent-macos"
    return "FocusFlowAgent"


def clean():
    for path in (DIST_DIR, BUILD_DIR, SPEC_FILE):
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()


def main():
    clean()
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--onefile",
        "--name",
        agent_name(),
        "--distpath",
        str(DIST_DIR),
        "--workpath",
        str(BUILD_DIR),
        str(ENTRYPOINT),
    ]
    subprocess.run(cmd, check=True)
    print(f"Built agent in {DIST_DIR}")


if __name__ == "__main__":
    main()
