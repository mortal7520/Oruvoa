"""PEP 517 / setuptools build hook with zero-dep stdlib fallback for bare Python 3.12+."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys


def _bundle_assets(root: Path, build_lib: Path) -> None:
    dst = build_lib / "writehub" / "_bundled"
    dst.mkdir(parents=True, exist_ok=True)
    mpath = root / "modules.json"
    if mpath.is_file():
        shutil.copy2(mpath, dst / "modules.json")
    for sub in ("packs", "public"):
        src_d = root / sub
        if src_d.is_dir():
            shutil.copytree(src_d, dst / sub, dirs_exist_ok=True)
    prov = root / "docs" / "provenance.json"
    if prov.is_file():
        (dst / "docs").mkdir(parents=True, exist_ok=True)
        shutil.copy2(prov, dst / "docs" / "provenance.json")


def _stdlib_build_py(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build_py"])
    ap.add_argument("--build-lib", required=True)
    args = ap.parse_args(argv)
    root = Path(__file__).resolve().parent
    out = Path(args.build_lib).resolve()
    ign = shutil.ignore_patterns("__pycache__", "*.pyc")
    for pkg in ("writehub", "oruvoa", "evals"):
        src_pkg = root / pkg
        if src_pkg.is_dir():
            shutil.copytree(src_pkg, out / pkg, ignore=ign, dirs_exist_ok=True)
    _bundle_assets(root, out)
    return 0


try:
    from setuptools import setup
    from setuptools.command.build_py import build_py as _build_py
except ModuleNotFoundError:
    if __name__ == "__main__":
        raise SystemExit(_stdlib_build_py(sys.argv[1:]))
else:

    class _BuildPyWithAssets(_build_py):
        """Copy repo-root runtime assets into writehub/_bundled/ when building wheels."""

        def run(self) -> None:
            super().run()
            _bundle_assets(Path(__file__).resolve().parent, Path(self.build_lib))

    setup(cmdclass={"build_py": _BuildPyWithAssets})
