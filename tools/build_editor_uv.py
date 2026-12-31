"""Compile the optional offline UV packer shipped with the material editor."""
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1] / "src/buildbible/extensions/editor_studio/unwrapper"


def main():
    name = "xatlas_cli.exe" if os.name == "nt" else "xatlas_cli"
    command = [os.environ.get("CXX", "g++"), "-std=c++17", "-O2", "-DXA_MULTITHREADED=0",
               "xatlas.cpp", "xatlas_cli.cpp", "-o", name]
    subprocess.run(command, cwd=ROOT, check=True)
    print(ROOT / name)


if __name__ == "__main__":
    main()
