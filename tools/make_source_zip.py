"""生成源码包 zip（交付三件之一）。

    python tools/make_source_zip.py

产物：dist/<产品名>_v<版本>_源码.zip
顶层目录 = 产品名，排除构建产物与缓存。
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.constants import APP_FILE_STEM, APP_VERSION  # noqa: E402

EXCLUDE_DIRS = {
    "build", "dist", "__pycache__", ".git", ".venv", "venv",
    ".idea", ".vscode", ".mypy_cache", ".pytest_cache",
}
EXCLUDE_SUFFIXES = {".pyc", ".pyo", ".log", ".zip", ".bak", ".exe", ".msi"}
EXCLUDE_PREFIXES = ("_ui_shots", "_verify", ".bak_")


def should_skip(path: Path) -> bool:
    rel = path.relative_to(ROOT)
    if any(part in EXCLUDE_DIRS for part in rel.parts):
        return True
    name = path.name
    if path.is_dir():
        return name.startswith(EXCLUDE_PREFIXES)
    if path.suffix.lower() in EXCLUDE_SUFFIXES:
        return True
    return name.startswith(EXCLUDE_PREFIXES)


def main() -> int:
    files: list[Path] = []
    for p in ROOT.rglob("*"):
        if p.is_dir():
            continue
        if should_skip(p):
            continue
        files.append(p)

    files.sort(key=lambda p: p.relative_to(ROOT).as_posix())

    out_dir = ROOT / "dist"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{APP_FILE_STEM}_v{APP_VERSION}_源码.zip"

    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for f in files:
            rel = f.relative_to(ROOT)
            zf.write(f, arcname=f"{APP_FILE_STEM}/{rel.as_posix()}")

    size_kb = out.stat().st_size / 1024
    print(f"{out.name}  {size_kb:.1f} KB  {len(files)} 个文件")
    for f in files:
        print(f"  + {f.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
