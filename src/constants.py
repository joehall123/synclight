"""Syncthing 托盘 —— 全局常量与路径解析。

版本号唯一数据源：本文件的 APP_VERSION。打包 spec、关于对话框、
交付件命名全部从这里取，禁止在别处硬编码。
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

# ── 身份 ────────────────────────────────────────────────────────────────
APP_NAME = "Syncthing 托盘"        # 界面显示（带空格，便于阅读）
APP_FILE_STEM = "Syncthing托盘"    # 文件名前缀（不带空格，便于命令行）
APP_VERSION = "1.0.0"
APP_ID = "SyncthingTray"

# ── Syncthing REST API ──────────────────────────────────────────────────
API_HOST = "127.0.0.1"
API_PORT = 8384
API_BASE = f"http://{API_HOST}:{API_PORT}"

POLL_INTERVAL_MS = 2000
HTTP_TIMEOUT_S = 3.0

# ── 状态色（与设计图一致） ───────────────────────────────────────────────
STATE_GREEN = "green"    # 已同步
STATE_BLUE = "blue"      # 同步中
STATE_YELLOW = "yellow"  # 设备离线
STATE_RED = "red"        # 文件夹报错 / 全局错误
STATE_GRAY = "gray"      # 未运行 / API 不通

STATE_COLORS = {
    STATE_GREEN: "#639922",
    STATE_BLUE: "#378ADD",
    STATE_YELLOW: "#EF9F27",
    STATE_RED: "#E24B4A",
    STATE_GRAY: "#B4B2A9",
}

STATE_LABELS = {
    STATE_GREEN: "已同步",
    STATE_BLUE: "同步中",
    STATE_YELLOW: "设备离线",
    STATE_RED: "文件夹报错",
    STATE_GRAY: "未运行",
}


# ── 路径 ────────────────────────────────────────────────────────────────
def local_appdata() -> Path:
    raw = os.environ.get("LOCALAPPDATA")
    if not raw:
        raise RuntimeError("环境变量 LOCALAPPDATA 缺失，无法定位 Syncthing 配置目录")
    return Path(raw)


def syncthing_config_dir() -> Path:
    """Syncthing 自身的配置/索引目录（与可执行文件位置无关）。"""
    return local_appdata() / "Syncthing"


def syncthing_config_file() -> Path:
    return syncthing_config_dir() / "config.xml"


def app_data_dir() -> Path:
    """本托盘自己的数据目录（日志、上次版本号等）。"""
    d = local_appdata() / APP_ID
    d.mkdir(parents=True, exist_ok=True)
    return d


def log_dir() -> Path:
    d = app_data_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    """打包后为 exe 所在目录；开发时为工程根目录。"""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def find_syncthing_exe() -> Path | None:
    """按优先级查找 syncthing.exe。

    1. 环境变量 SYNCTHING_EXE（便于临时指定）
    2. 与本托盘同目录（便携组合式部署）
    3. %LOCALAPPDATA%\\Programs\\Syncthing\\（本机正式位置）
    4. PATH 中查找
    """
    candidates: list[Path] = []

    env = os.environ.get("SYNCTHING_EXE")
    if env:
        candidates.append(Path(env))

    candidates.append(app_dir() / "syncthing.exe")
    candidates.append(local_appdata() / "Programs" / "Syncthing" / "syncthing.exe")

    for c in candidates:
        try:
            if c.is_file():
                return c
        except OSError:
            continue

    found = shutil.which("syncthing")
    if found:
        return Path(found)
    return None
