"""生成 exe 图标 app.ico（多尺寸，PNG 压缩格式）。

    python tools/make_ico.py
产出 assets/app.ico，供 PyInstaller spec 使用。
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QBuffer, QByteArray  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

from src.constants import STATE_GREEN  # noqa: E402
from src.icons import render_state_pixmap  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256)


def png_bytes(size: int) -> bytes:
    pm = render_state_pixmap(STATE_GREEN, size)
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QBuffer.OpenModeFlag.WriteOnly)
    if not pm.save(buf, "PNG"):
        raise RuntimeError(f"保存 {size}px PNG 失败")
    buf.close()
    return bytes(ba)


def build_ico(entries: list[tuple[int, bytes]]) -> bytes:
    header = struct.pack("<HHH", 0, 1, len(entries))
    dir_size = 16 * len(entries)
    offset = 6 + dir_size
    directory = b""
    blob = b""
    for size, data in entries:
        dim = 0 if size >= 256 else size
        directory += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
        blob += data
    return header + directory + blob


def main() -> int:
    QGuiApplication(sys.argv)
    entries = [(s, png_bytes(s)) for s in SIZES]
    out = ROOT / "assets" / "app.ico"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(build_ico(entries))
    print(f"{out}  {out.stat().st_size} bytes  sizes={SIZES}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
