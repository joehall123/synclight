"""Syncthing 托盘 —— 程序入口。

参数：
    （无）        正常启动
    --autostart   开机自启模式（不弹首启说明）
    --selftest    无界面自检，返回码 0 表示一切正常
    --about       只弹说明后退出
"""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler

from PySide6.QtCore import QLockFile
from PySide6.QtWidgets import QApplication, QMessageBox

from src.api import SyncthingClient, read_api_key, read_gui_address
from src.constants import (
    APP_ID,
    APP_NAME,
    APP_VERSION,
    STATE_COLORS,
    app_data_dir,
    find_syncthing_exe,
    log_dir,
    syncthing_config_file,
)
from src.style import DIALOG_QSS
from src.tray import TrayApp


def setup_logging() -> None:
    logfile = log_dir() / "tray.log"
    handlers: list[logging.Handler] = [
        RotatingFileHandler(logfile, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    ]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler(sys.stderr))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        handlers=handlers,
    )


def run_selftest() -> int:
    """无界面自检：配置、密钥、可执行文件、API、图标生成。

    打包后为 GUI 子系统程序，stdout 不可见，因此结果同时写入
    logs/selftest.txt；调用方以外层退出码判定成败。
    """
    lines: list[str] = []

    def out(msg: str = "") -> None:
        lines.append(str(msg))
        try:
            print(msg)
        except Exception:
            pass

    ok = True
    out(f"{APP_NAME} v{APP_VERSION} 自检")
    out("-" * 52)

    cfg = syncthing_config_file()
    out(f"配置文件      : {cfg}  {'OK' if cfg.is_file() else 'MISSING'}")
    ok = ok and cfg.is_file()

    try:
        key = read_api_key()
        out(f"API Key       : {key[:6]}…{key[-4:]}  OK")
    except Exception as exc:
        out(f"API Key       : 失败 -> {exc}")
        ok = False

    exe = find_syncthing_exe()
    out(f"syncthing.exe : {exe if exe else 'NOT FOUND'}")
    ok = ok and exe is not None

    out(f"GUI 地址      : {read_gui_address()}")

    from src.icons import ensure_checkbox_assets, state_icon

    try:
        for st in STATE_COLORS:
            icon = state_icon(st)
            if icon.isNull():
                raise RuntimeError(f"图标生成为空：{st}")
        off, on = ensure_checkbox_assets()
        out(f"图标生成      : 5 状态 OK，勾选素材 {off.name}/{on.name}  OK")
    except Exception as exc:
        out(f"图标生成      : 失败 -> {exc}")
        ok = False

    try:
        client = SyncthingClient()
        snap = client.snapshot()
        if snap.reachable:
            out(f"API 连通      : OK  {snap.version}")
            out(f"托盘状态      : {snap.state}")
            out(f"设备          : {snap.devices_online}/{snap.devices_total} 在线")
            out(f"文件夹        : {len(snap.folders)} 个")
            for f in snap.folders:
                flag = "ERR" if f.has_error else f.state
                out(f"   - {f.label:<12} {flag}")
        else:
            out(f"API 连通      : 未运行（{snap.last_error}）")
            out("                注：自检时 Syncthing 未启动属于正常情况")
    except Exception as exc:
        out(f"API 检查      : 失败 -> {exc}")
        ok = False

    out("-" * 52)
    out("自检结果      : %s" % ("全部通过" if ok else "存在问题，见上"))

    try:
        target = log_dir() / "selftest.txt"
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        try:
            print(f"（结果已写入 {target}）")
        except Exception:
            pass
    except OSError:
        pass

    return 0 if ok else 1


def main() -> int:
    setup_logging()
    log = logging.getLogger("main")
    argv = sys.argv[1:]
    autostart = "--autostart" in argv

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName(APP_ID)
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(DIALOG_QSS)

    if "--selftest" in argv:
        return run_selftest()

    lock_path = app_data_dir() / "tray.lock"
    lock = QLockFile(str(lock_path))
    lock.setStaleLockTime(30_000)
    if not lock.tryLock(200):
        log.warning("已有实例在运行，本次退出")
        return 0

    if "--about" in argv:
        QMessageBox.information(
            None,
            f"{APP_NAME} v{APP_VERSION}",
            "Syncthing 托盘：在系统托盘显示 Syncthing 运行状态，并提供启动 / 停止控制。",
        )
        return 0

    try:
        tray = TrayApp(app, autostart_mode=autostart)
    except Exception as exc:
        log.exception("托盘初始化失败")
        QMessageBox.critical(None, APP_NAME, f"启动失败：{exc}")
        return 1

    log.info("%s v%s 启动（autostart=%s）", APP_NAME, APP_VERSION, autostart)
    code = app.exec()
    try:
        lock.unlock()
    except Exception:
        pass
    return code


if __name__ == "__main__":
    sys.exit(main())
