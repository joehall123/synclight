"""UI 冒烟测试：图标渲染、勾选素材尺寸、菜单样式关键项。

    python tests/ui_check.py
返回码 0 = 全部通过。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QSize, Qt  # noqa: E402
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

failures: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(f"  {'OK  ' if cond else 'FAIL'} {msg}")
    if not cond:
        failures.append(msg)


def test_icons() -> None:
    print("[图标]")
    for state in (STATE_GREEN, STATE_BLUE, STATE_YELLOW, STATE_RED, STATE_GRAY):
        pm = render_state_pixmap(state, 64)
        check(not pm.isNull(), f"{STATE_LABELS[state]} 图标非空")
        check(pm.width() == 64 and pm.height() == 64, f"{STATE_LABELS[state]} 尺寸 64x64")


def test_checkbox_assets() -> None:
    print("[勾选素材]")
    off, on = ensure_checkbox_assets()
    for pth, label in ((off, "未选中"), (on, "选中")):
        check(pth.is_file(), f"{label} 素材文件存在")
        pm = QPixmap(str(pth))
        check(pm.width() == 20 and pm.height() == 20, f"{label} 素材尺寸 20x20（规范要求 20px）")
    # 选中态必须是蓝底：统计偏蓝像素占比（避开白色勾与抗锯齿边缘）
    pm = QPixmap(str(on))
    img = pm.toImage()
    blue = 0
    total = 0
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            total += 1
            if c.blue() > 180 and c.red() < 120:
                blue += 1
    ratio = blue / total if total else 0
    check(ratio > 0.35, f"选中态为蓝底（蓝色像素占比 {ratio:.0%}，主色 #378ADD）")


def test_menu_style() -> None:
    print("[菜单样式]")
    off, on = ensure_checkbox_assets()
    qss = menu_qss(off, on)
    check("background: #FFFFFF" in qss, "菜单白底")
    check("width: 20px" in qss and "height: 20px" in qss, "勾选框 20px")
    check("QMenu::indicator:checked" in qss, "存在选中态样式")
    check(off.as_posix() in qss and on.as_posix() in qss, "勾选素材路径已注入 QSS")

    menu = QMenu()
    menu.setStyleSheet(qss)
    from PySide6.QtGui import QAction

    a1 = QAction("已同步 · 2/2 设备在线")
    a1.setEnabled(False)
    a2 = QAction("打开 Web 界面")
    a3 = QAction("开机自启动")
    a3.setCheckable(True)
    for a in (a1, a2, a3):
        menu.addAction(a)
    check(len(menu.actions()) == 3, "菜单动作数量正确")
    check(a3.isCheckable(), "开机自启动为可勾选项")
    hint = menu.sizeHint()
    check(hint.width() > 0 and hint.height() > 0, f"菜单尺寸提示有效 ({hint.width()}x{hint.height()})")
    menu.deleteLater()


def test_tray_icon_sizes() -> None:
    print("[托盘尺寸可辨识性]")
    out = ROOT / "build" / "preview_icons_16px.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    states = [STATE_GREEN, STATE_BLUE, STATE_YELLOW, STATE_RED, STATE_GRAY]
    scale, pad = 8, 18
    cell = 16 * scale
    width = cell * len(states) + pad * (len(states) + 1)
    height = cell + pad * 2 + 26
    pm = QPixmap(width, height)
    pm.fill(QColor("#F2F2F2"))
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
    for i, st in enumerate(states):
        small = render_state_pixmap(st, 16)
        x = pad + i * (cell + pad)
        p.drawPixmap(x, pad, small.scaled(cell, cell, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation))
        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(12)
        p.setFont(f)
        p.setPen(QColor("#444444"))
        p.drawText(x, pad + cell + 18, STATE_LABELS[st])
    p.end()
    pm.save(str(out), "PNG")
    check(out.is_file(), f"16px 放大对比图已生成 {out.name}")


def main() -> int:
    app = QApplication(sys.argv)  # noqa: F841
    test_icons()
    test_checkbox_assets()
    test_menu_style()
    test_tray_icon_sizes()
    print()
    if failures:
        print(f"失败 {len(failures)} 项：")
        for f in failures:
            print("  -", f)
        return 1
    print("UI 冒烟测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
