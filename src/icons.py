"""托盘图标与菜单素材绘制。

全部用 QPainter 矢量绘制，不依赖外部图片文件，
避免打包时漏带 assets 导致的空白图标。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap

from .constants import (
    STATE_BLUE,
    STATE_COLORS,
    STATE_GRAY,
    STATE_GREEN,
    STATE_RED,
    STATE_YELLOW,
    app_data_dir,
)

BASE = 64.0  # 绘制坐标系基准


def _new_pixmap(size: int) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    return pm


def _glyph_pen(color: QColor, width: float) -> QPen:
    return QPen(
        color,
        width,
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )


def _draw_glyph(p: QPainter, state: str) -> None:
    white = QColor("#FFFFFF")
    if state in (STATE_GREEN, STATE_BLUE):
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(_glyph_pen(white, 4.2))
        p.drawLine(QPointF(22, 48), QPointF(22, 15))
        p.drawLine(QPointF(22, 15), QPointF(13, 24))
        p.drawLine(QPointF(22, 15), QPointF(31, 24))
        p.drawLine(QPointF(42, 16), QPointF(42, 49))
        p.drawLine(QPointF(42, 49), QPointF(33, 40))
        p.drawLine(QPointF(42, 49), QPointF(51, 40))
    elif state == STATE_YELLOW:
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(_glyph_pen(white, 5.0))
        p.drawLine(QPointF(32, 15), QPointF(32, 38))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(white)
        p.drawEllipse(QPointF(32, 48), 3.8, 3.8)
    elif state == STATE_RED:
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(_glyph_pen(white, 5.4))
        p.drawLine(QPointF(21, 21), QPointF(43, 43))
        p.drawLine(QPointF(43, 21), QPointF(21, 43))
    else:
        # 未运行：暂停双竖杠。16px 托盘尺寸下方框+横线会糊成一块，竖杠最清晰。
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(_glyph_pen(white, 6.0))
        p.drawLine(QPointF(25, 19), QPointF(25, 45))
        p.drawLine(QPointF(39, 19), QPointF(39, 45))


def render_state_pixmap(state: str, pixel_size: int = 128) -> QPixmap:
    """绘制指定状态的托盘图标位图。"""
    pm = _new_pixmap(pixel_size)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(pixel_size / BASE, pixel_size / BASE)

    color = QColor(STATE_COLORS.get(state, STATE_COLORS[STATE_GRAY]))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawEllipse(QRectF(1.5, 1.5, BASE - 3.0, BASE - 3.0))

    _draw_glyph(p, state)
    p.end()

    pm.setDevicePixelRatio(pixel_size / 32.0)
    return pm


def state_icon(state: str) -> QIcon:
    icon = QIcon()
    for px in (64, 128, 256):
        icon.addPixmap(render_state_pixmap(state, px))
    return icon


def save_png(pixmap: QPixmap, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not pixmap.save(str(path), "PNG"):
        raise OSError(f"写入图片失败：{path}")


def ensure_checkbox_assets() -> tuple[Path, Path]:
    """生成菜单勾选框素材（规范：宽体方框 20px，选中蓝底白勾）。

    返回 (未选中图路径, 选中图路径)。
    """
    assets = app_data_dir() / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    box = 20
    unchecked_path = assets / "checkbox_off.png"
    checked_path = assets / "checkbox_on.png"

    # 未选中：白底 + 灰色边框
    pm = _new_pixmap(box)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(QPen(QColor("#BFBFBF"), 1.2))
    p.setBrush(QColor("#FFFFFF"))
    p.drawRoundedRect(QRectF(1, 1, box - 2, box - 2), 4.0, 4.0)
    p.end()
    save_png(pm, unchecked_path)

    # 选中：蓝底 + 白勾
    pm = _new_pixmap(box)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#378ADD"))
    p.drawRoundedRect(QRectF(1, 1, box - 2, box - 2), 4.0, 4.0)
    p.setPen(_glyph_pen(QColor("#FFFFFF"), 2.2))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawLine(QPointF(5.0, 10.4), QPointF(8.6, 14.2))
    p.drawLine(QPointF(8.6, 14.2), QPointF(15.2, 6.2))
    p.end()
    save_png(pm, checked_path)

    return unchecked_path, checked_path
