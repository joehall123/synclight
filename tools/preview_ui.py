"""离屏渲染 UI 预览图，供人工核对视觉效果。

只用于开发期出图，不参与打包。
    python tools/preview_ui.py
产出 build/preview_icons.png / build/preview_menu.png
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from src.constants import (  # noqa: E402
    STATE_BLUE,
    STATE_COLORS,
    STATE_GRAY,
    STATE_GREEN,
    STATE_LABELS,
    STATE_RED,
    STATE_YELLOW,
)
from src.icons import ensure_checkbox_assets, render_state_pixmap  # noqa: E402
from src.style import menu_qss  # noqa: E402

OUT = ROOT / "build"


def render_icons_sheet() -> Path:
    order = [STATE_GREEN, STATE_BLUE, STATE_YELLOW, STATE_RED, STATE_GRAY]
    cell_w, icon_px, top = 150, 112, 28
    width, height = cell_w * len(order), 190

    pm = QPixmap(width, height)
    pm.fill(QColor("#FFFFFF"))
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

    for i, state in enumerate(order):
        cx = cell_w * i + cell_w / 2
        icon = render_state_pixmap(state, icon_px)
        p.drawPixmap(int(cx - icon_px / 2), top, icon)

        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(17)
        f.setWeight(QFont.Weight.Medium)
        p.setFont(f)
        p.setPen(QColor("#1A1A1A"))
        p.drawText(QRectF(cell_w * i, top + icon_px + 14, cell_w, 30), Qt.AlignmentFlag.AlignHCenter, STATE_LABELS[state])

        f2 = QFont("Microsoft YaHei UI")
        f2.setPixelSize(13)
        p.setFont(f2)
        p.setPen(QColor("#8A8A8A"))
        p.drawText(QRectF(cell_w * i, top + icon_px + 40, cell_w, 24), Qt.AlignmentFlag.AlignHCenter, STATE_COLORS[state])

    p.end()
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "preview_icons.png"
    pm.save(str(path), "PNG")
    return path


def build_preview_menu(checked: bool) -> QMenu:
    from PySide6.QtGui import QAction

    off, on = ensure_checkbox_assets()
    menu = QMenu()
    menu.setStyleSheet(menu_qss(off, on))

    header = QAction("已同步 · 2/2 设备在线")
    header.setEnabled(False)
    act_open = QAction("打开 Web 界面")
    act_stop = QAction("停止 Syncthing")
    act_start = QAction("开机自启动")
    act_start.setCheckable(True)
    act_start.setChecked(checked)
    act_about = QAction("关于 v1.0.0")
    act_quit = QAction("退出托盘")

    menu.addAction(header)
    menu.addSeparator()
    menu.addAction(act_open)
    menu.addSeparator()
    menu.addAction(act_stop)
    menu.addSeparator()
    menu.addAction(act_start)
    menu.addAction(act_about)
    menu.addSeparator()
    menu.addAction(act_quit)
    return menu


def render_menu(checked: bool, name: str) -> Path:
    """用 render() 把菜单画到 QPixmap。

    不使用 grab()（popup 窗口未显示时尺寸为 0），
    也不使用屏幕抓取（会打扰桌面且受窗口焦点影响）。
    """
    from PySide6.QtCore import QSize

    menu = build_preview_menu(checked)
    menu.ensurePolished()
    hint = menu.sizeHint()
    if hint.isEmpty():
        hint = QSize(260, 320)
    menu.resize(hint)

    pm = QPixmap(menu.size())
    pm.fill(QColor(0, 0, 0, 0))
    menu.render(pm)

    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    pm.save(str(path), "PNG")
    return path


def main() -> int:
    app = QApplication(sys.argv)
    a = render_icons_sheet()
    b = render_menu(False, "preview_menu_unchecked.png")
    c = render_menu(True, "preview_menu_checked.png")
    for pth in (a, b, c):
        pm = QPixmap(str(pth))
        print(f"{pth}  {pm.width()}x{pm.height()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
