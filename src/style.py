"""界面样式集中定义（单一数据源）。

菜单、对话框的 QSS 都在这里，预览脚本与运行时共用同一份，
避免“调好的样式只存在于某一个人的截图里”。
"""

from __future__ import annotations

from pathlib import Path


def menu_qss(checkbox_off: Path, checkbox_on: Path) -> str:
    """右键菜单样式。白底、20px 方框勾选、选中行浅蓝。"""
    off_url = Path(checkbox_off).as_posix()
    on_url = Path(checkbox_on).as_posix()
    return f"""
    QMenu {{
        background: #FFFFFF;
        border: 1px solid #D6D6D6;
        border-radius: 8px;
        padding: 5px 0px;
        font-family: "Microsoft YaHei UI", "Microsoft YaHei", sans-serif;
        font-size: 13px;
        color: #1A1A1A;
    }}
    QMenu::item {{
        padding: 8px 26px 8px 34px;
        background: transparent;
    }}
    QMenu::item:selected {{
        background: #EAF2FD;
        color: #0B3D91;
    }}
    QMenu::item:disabled {{
        color: #9A9A9A;
    }}
    QMenu::separator {{
        height: 1px;
        background: #E8E8E8;
        margin: 5px 10px;
    }}
    QMenu::indicator {{
        width: 20px;
        height: 20px;
        margin-left: 8px;
        image: url("{off_url}");
    }}
    QMenu::indicator:checked {{
        image: url("{on_url}");
    }}
    """


DIALOG_QSS = """
QMessageBox {
    background: #FFFFFF;
}
QMessageBox QLabel {
    color: #1A1A1A;
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", sans-serif;
    font-size: 13px;
}
QMessageBox QPushButton {
    background: #FFFFFF;
    border: 1px solid #C8C8C8;
    border-radius: 6px;
    padding: 5px 18px;
    min-width: 64px;
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", sans-serif;
    font-size: 13px;
}
QMessageBox QPushButton:hover {
    background: #F2F6FC;
    border-color: #378ADD;
}
QMessageBox QPushButton:default {
    background: #378ADD;
    border-color: #378ADD;
    color: #FFFFFF;
}
"""
