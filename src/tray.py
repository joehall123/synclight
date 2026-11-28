"""托盘主体：状态轮询、图标更新、菜单动作、Syncthing 进程控制。"""

from __future__ import annotations

import logging
import subprocess
import sys
import winreg
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu, QMessageBox, QSystemTrayIcon

from .api import SyncthingClient, Snapshot, human_rate, read_gui_address
from .constants import (
    APP_NAME,
    APP_VERSION,
    POLL_INTERVAL_MS,
    STATE_BLUE,
    STATE_GRAY,
    STATE_GREEN,
    STATE_LABELS,
    STATE_RED,
    STATE_YELLOW,
    app_data_dir,
    find_syncthing_exe,
)
from .icons import ensure_checkbox_assets, state_icon
from .style import menu_qss

log = logging.getLogger(__name__)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "SyncthingTray"

CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008


class Poller(QThread):
    """后台轮询线程，避免 REST 请求阻塞界面。"""

    snapshotReady = Signal(object)

    def __init__(self, client: SyncthingClient, interval_ms: int = POLL_INTERVAL_MS, parent=None):
        super().__init__(parent)
        self._client = client
        self._interval = max(interval_ms, 500)
        self._stopping = False

    def stop(self) -> None:
        self._stopping = True
        self.wait(3000)

    def run(self) -> None:
        step = 100
        while not self._stopping:
            try:
                snap = self._client.snapshot()
            except Exception as exc:  # 轮询绝不能因单次异常而终止
                log.exception("轮询异常")
                snap = Snapshot(reachable=False, last_error=str(exc))
            self.snapshotReady.emit(snap)
            slept = 0
            while slept < self._interval and not self._stopping:
                self.msleep(step)
                slept += step


def is_autostart_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, RUN_VALUE)
            return bool(value)
    except FileNotFoundError:
        return False
    except OSError as exc:
        log.warning("读取开机自启项失败：%s", exc)
        return False


def set_autostart(enabled: bool) -> bool:
    """写入/删除 HKCU Run 项。返回是否成功。"""
    try:
        if enabled:
            exe = Path(sys.executable) if getattr(sys, "frozen", False) else None
            if exe is None:
                log.warning("开发模式不写开机自启（未打包）")
                return False
            cmd = f'"{exe}" --autostart'
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, cmd)
        else:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.DeleteValue(key, RUN_VALUE)
            except FileNotFoundError:
                pass
        return True
    except OSError as exc:
        log.error("设置开机自启失败：%s", exc)
        return False


class TrayApp(QSystemTrayIcon):
    """系统托盘应用。"""

    def __init__(self, app, autostart_mode: bool = False):
        super().__init__()
        self._app = app
        self._snap = Snapshot(reachable=False)
        self._last_state = STATE_GRAY
        self._syncthing_exe = find_syncthing_exe()
        self._proc: subprocess.Popen | None = None
        self._click_timer: QTimer | None = None

        self._client = SyncthingClient()
        self._build_menu()

        self.setIcon(state_icon(STATE_GRAY))
        self.setToolTip(f"{APP_NAME} v{APP_VERSION}\n正在检测 Syncthing 状态…")
        self.activated.connect(self._on_activated)
        self.show()

        self._poller = Poller(self._client, parent=None)
        self._poller.snapshotReady.connect(self._on_snapshot)
        self._poller.start()

        if not autostart_mode:
            QTimer.singleShot(600, self._maybe_show_notes)

    # ── 菜单 ────────────────────────────────────────────────────────────
    def _build_menu(self) -> None:
        off_png, on_png = ensure_checkbox_assets()

        menu = QMenu()
        menu.setStyleSheet(menu_qss(off_png, on_png))

        self._act_header = QAction("检测中…", menu)
        self._act_header.setEnabled(False)
        self._act_open = QAction("打开 Web 界面", menu)
        self._act_toggle = QAction("启动 Syncthing", menu)
        self._act_autostart = QAction("开机自启动", menu)
        self._act_autostart.setCheckable(True)
        self._act_autostart.setChecked(is_autostart_enabled())
        self._act_about = QAction(f"关于 v{APP_VERSION}", menu)
        self._act_quit = QAction("退出托盘", menu)

        self._act_open.triggered.connect(self._open_web)
        self._act_toggle.triggered.connect(self._toggle_syncthing)
        self._act_autostart.toggled.connect(self._on_autostart_toggled)
        self._act_about.triggered.connect(self._show_about)
        self._act_quit.triggered.connect(self._quit)

        menu.addAction(self._act_header)
        menu.addSeparator()
        menu.addAction(self._act_open)
        menu.addSeparator()
        menu.addAction(self._act_toggle)
        menu.addSeparator()
        menu.addAction(self._act_autostart)
        menu.addAction(self._act_about)
        menu.addSeparator()
        menu.addAction(self._act_quit)

        self._menu = menu
        self.setContextMenu(menu)

    # ── 状态更新 ────────────────────────────────────────────────────────
    def _on_snapshot(self, snap: Snapshot) -> None:
        prev = self._snap
        self._snap = snap
        state = snap.state

        if not prev.reachable and snap.reachable:
            log.info("已连接 Syncthing %s", snap.version)
        elif prev.reachable and not snap.reachable:
            log.warning("与 Syncthing 断开：%s", snap.last_error)

        if state != self._last_state:
            log.info(
                "状态 %s -> %s（设备 %d/%d 在线）",
                self._last_state,
                state,
                snap.devices_online,
                snap.devices_total,
            )
            self.setIcon(state_icon(state))
            self._last_state = state

        self.setToolTip(self._tooltip_text(snap))

        if snap.reachable:
            online = f"{snap.devices_online}/{snap.devices_total} 设备在线"
            header = f"已同步 · {online}" if snap.state == STATE_GREEN else f"{STATE_LABELS[snap.state]} · {online}"
        else:
            header = "未运行 · 点击下方启动"
        self._act_header.setText(header)
        self._act_toggle.setText("停止 Syncthing" if snap.reachable else "启动 Syncthing")
        self._act_open.setEnabled(snap.reachable)

        self._notify_state_change(prev, snap)

    def _tooltip_text(self, snap: Snapshot) -> str:
        if not snap.reachable:
            return f"{APP_NAME} v{APP_VERSION}\n未运行（点击菜单启动）"
        lines = [
            f"{APP_NAME} v{APP_VERSION}",
            f"{STATE_LABELS[snap.state]} · {snap.devices_online}/{snap.devices_total} 设备在线",
            f"↓ {human_rate(snap.down_bps)}   ↑ {human_rate(snap.up_bps)}",
        ]
        bad = [f"{f.label}：{f.message or '报错'}" for f in snap.folders if f.has_error]
        if bad:
            lines.append(bad[0])
        return "\n".join(lines)

    def _notify_state_change(self, prev: Snapshot, cur: Snapshot) -> None:
        """只在状态跨档变化时提示，避免每次轮询刷屏。"""
        if prev.reachable == cur.reachable and prev.state == cur.state:
            return
        if cur.state == STATE_RED:
            detail = "; ".join(f"{f.label}：{f.message or '报错'}" for f in cur.folders if f.has_error)
            if not detail:
                detail = "; ".join(cur.global_errors) or "Syncthing 报错"
            self.showMessage("Syncthing 异常", detail[:200], QSystemTrayIcon.MessageIcon.Critical, 8000)
        elif prev.state == STATE_RED and cur.state != STATE_RED:
            self.showMessage("Syncthing 已恢复", "文件夹错误已清除", QSystemTrayIcon.MessageIcon.Information, 4000)
        elif cur.state == STATE_YELLOW:
            self.showMessage("设备离线", "有已配置设备未连接", QSystemTrayIcon.MessageIcon.Warning, 5000)

    # ── 交互 ────────────────────────────────────────────────────────────
    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            if self._click_timer:
                self._click_timer.stop()
                self._click_timer = None
            self._open_web()
        elif reason == QSystemTrayIcon.ActivationReason.Trigger:
            # 延迟弹菜单，给双击留出判定窗口
            if self._click_timer:
                self._click_timer.stop()
            self._click_timer = QTimer(self)
            self._click_timer.setSingleShot(True)
            self._click_timer.timeout.connect(self._popup_menu)
            self._click_timer.start(220)

    def _popup_menu(self) -> None:
        self._click_timer = None
        from PySide6.QtGui import QCursor

        self._menu.popup(QCursor.pos())

    def _open_web(self) -> None:
        if not self._snap.reachable:
            self.showMessage(APP_NAME, "Syncthing 未运行，请先从菜单启动", QSystemTrayIcon.MessageIcon.Information, 4000)
            return
        url = read_gui_address()
        try:
            import webbrowser

            webbrowser.open(url)
        except Exception as exc:
            log.error("打开 Web 界面失败：%s", exc)
            self.showMessage(APP_NAME, f"打开浏览器失败：{exc}", QSystemTrayIcon.MessageIcon.Warning, 5000)

    def _toggle_syncthing(self) -> None:
        if self._snap.reachable:
            self._stop_syncthing()
        else:
            self._start_syncthing()

    def _start_syncthing(self) -> None:
        exe = self._syncthing_exe or find_syncthing_exe()
        if not exe:
            self.showMessage(
                APP_NAME,
                "找不到 syncthing.exe。请确认已安装在\n%LOCALAPPDATA%\\Programs\\Syncthing\\",
                QSystemTrayIcon.MessageIcon.Critical,
                8000,
            )
            return
        self._syncthing_exe = exe
        try:
            self._proc = subprocess.Popen(
                [str(exe), "--no-browser", "--no-restart"],
                cwd=str(exe.parent),
                creationflags=CREATE_NO_WINDOW | DETACHED_PROCESS,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            log.error("启动 Syncthing 失败：%s", exc)
            self.showMessage(APP_NAME, f"启动失败：{exc}", QSystemTrayIcon.MessageIcon.Critical, 8000)
            return
        log.info("已启动 Syncthing：%s (pid=%s)", exe, self._proc.pid)
        self._act_toggle.setText("停止 Syncthing")

    def _stop_syncthing(self) -> None:
        try:
            self._client.shutdown()
            log.info("已通过 API 请求 Syncthing 关闭")
        except Exception as exc:
            log.warning("API 关闭失败，尝试结束进程：%s", exc)
            self._kill_process()

    def _kill_process(self) -> None:
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=5)
                return
            except Exception as exc:
                log.warning("终止进程失败：%s", exc)
        try:
            subprocess.run(
                ["taskkill", "/IM", "syncthing.exe", "/F"],
                creationflags=CREATE_NO_WINDOW,
                capture_output=True,
                timeout=10,
            )
        except Exception as exc:
            log.error("taskkill 失败：%s", exc)

    def _on_autostart_toggled(self, checked: bool) -> None:
        if set_autostart(checked):
            log.info("开机自启 -> %s", checked)
        else:
            self.showMessage(
                APP_NAME,
                "开机自启设置失败（开发模式下不可用，打包后生效）",
                QSystemTrayIcon.MessageIcon.Warning,
                5000,
            )
            self._act_autostart.blockSignals(True)
            self._act_autostart.setChecked(is_autostart_enabled())
            self._act_autostart.blockSignals(False)

    def _quit(self) -> None:
        log.info("退出托盘（Syncthing 保持当前状态）")
        try:
            self._poller.stop()
        except Exception:
            pass
        self.hide()
        self._app.quit()

    # ── 首次运行 / 版本变更说明 ─────────────────────────────────────────
    def _maybe_show_notes(self) -> None:
        marker = app_data_dir() / "last_version.txt"
        try:
            if marker.is_file() and marker.read_text(encoding="utf-8").strip() == APP_VERSION:
                return
        except OSError:
            pass
        self._show_about(first_run=True)
        try:
            marker.write_text(APP_VERSION, encoding="utf-8")
        except OSError as exc:
            log.warning("写入版本标记失败：%s", exc)

    def _show_about(self, first_run: bool = False) -> None:
        title = f"{APP_NAME} v{APP_VERSION}"
        body = (
            f"<b>{title}</b><br><br>"
            "托盘图标含义：<br>"
            "&nbsp;&nbsp;绿 = 已同步&nbsp;&nbsp; 蓝 = 同步中<br>"
            "&nbsp;&nbsp;黄 = 设备离线&nbsp;&nbsp; 红 = 文件夹报错&nbsp;&nbsp; 灰 = 未运行<br><br>"
            "用法：<br>"
            "&nbsp;&nbsp;· 左键单击 = 弹出菜单<br>"
            "&nbsp;&nbsp;· 双击 = 打开 Syncthing 网页界面<br>"
            "&nbsp;&nbsp;· 菜单可启动 / 停止 Syncthing、设置开机自启<br><br>"
            "注意：退出托盘<b>不会</b>停止 Syncthing，同步继续运行。<br>"
            "如需停止同步，请用菜单里的「停止 Syncthing」。"
        )
        if first_run:
            QMessageBox.information(None, f"{title} — 使用说明", body)
        else:
            QMessageBox.about(None, f"关于 {title}", body)
