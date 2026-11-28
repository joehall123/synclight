"""Syncthing REST API 客户端与状态快照。

只依赖标准库（urllib），不引入 requests，减少打包体积与依赖风险。
所有失败都显式抛出或记录到 Snapshot.last_error，禁止静默吞掉。
"""

from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from .constants import (
    API_BASE,
    HTTP_TIMEOUT_S,
    STATE_BLUE,
    STATE_GRAY,
    STATE_GREEN,
    STATE_RED,
    STATE_YELLOW,
    syncthing_config_file,
)


class SyncthingError(RuntimeError):
    """与 Syncthing 通信失败。"""


def _build_opener() -> urllib.request.OpenerDirector:
    """显式禁用代理。

    Syncthing 的 API 只在回环地址上，一旦走系统代理（企业代理、
    安全软件、全局代理工具）就会被拦成 502/407，表现为“永远未运行”。
    """
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


_OPENER = _build_opener()


def read_api_key(config_file: Path | None = None) -> str:
    """从 Syncthing 的 config.xml 读取 GUI API Key。"""
    path = config_file or syncthing_config_file()
    if not path.is_file():
        raise SyncthingError(f"找不到 Syncthing 配置文件：{path}")
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise SyncthingError(f"配置文件解析失败：{exc}") from exc

    node = root.find(".//apikey")
    if node is None or not (node.text or "").strip():
        raise SyncthingError("config.xml 中未找到 apikey")
    return node.text.strip()


def read_gui_address(config_file: Path | None = None) -> str:
    """读取 GUI 监听地址，供“打开 Web 界面”使用。"""
    path = config_file or syncthing_config_file()
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return API_BASE
    node = root.find(".//gui/address")
    if node is None or not (node.text or "").strip():
        return API_BASE
    addr = node.text.strip()
    # 0.0.0.0 / [::] 之类监听地址对浏览器无意义，换成回环
    for wildcard in ("0.0.0.0", "[::]", "::"):
        if addr.startswith(wildcard):
            addr = addr.replace(wildcard, "127.0.0.1", 1)
            break
    if not addr.startswith("http"):
        addr = "http://" + addr
    return addr


@dataclass
class FolderInfo:
    id: str
    label: str
    state: str = "unknown"
    error_count: int = 0
    need_files: int = 0
    paused: bool = False
    message: str = ""

    @property
    def has_error(self) -> bool:
        return self.error_count > 0 or self.state == "error"


@dataclass
class Snapshot:
    reachable: bool = False
    version: str = ""
    own_id: str = ""
    devices_total: int = 0
    devices_online: int = 0
    folders: list[FolderInfo] = field(default_factory=list)
    global_errors: list[str] = field(default_factory=list)
    down_bps: float = 0.0
    up_bps: float = 0.0
    all_paused: bool = False
    last_error: str = ""

    @property
    def state(self) -> str:
        """按优先级判定托盘状态色。"""
        if not self.reachable:
            return STATE_GRAY
        if self.global_errors or any(f.has_error for f in self.folders):
            return STATE_RED
        if self.devices_online < self.devices_total:
            return STATE_YELLOW
        needs = any(f.need_files > 0 for f in self.folders)
        syncing = any(f.state in ("syncing", "sync-preparing", "scanning") for f in self.folders)
        if needs or syncing:
            return STATE_BLUE
        return STATE_GREEN

    @property
    def all_synced(self) -> bool:
        return self.state == STATE_GREEN


class SyncthingClient:
    """轻量 REST 客户端。实例内部保存速率差分状态。"""

    def __init__(self, base: str = API_BASE, api_key: str | None = None) -> None:
        self.base = base.rstrip("/")
        self._api_key = api_key
        self._prev_time: float | None = None
        self._prev_in = 0
        self._prev_out = 0
        self._version = ""

    # ── 基础请求 ────────────────────────────────────────────────────────
    @property
    def api_key(self) -> str:
        if self._api_key is None:
            self._api_key = read_api_key()
        return self._api_key

    def _request(self, path: str, method: str = "GET", timeout: float = HTTP_TIMEOUT_S) -> bytes:
        url = f"{self.base}{path}"
        req = urllib.request.Request(url, method=method)
        req.add_header("X-API-Key", self.api_key)
        try:
            with _OPENER.open(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            raise SyncthingError(f"HTTP {exc.code}：{path}") from exc
        except urllib.error.URLError as exc:
            raise SyncthingError(f"无法连接 Syncthing：{exc.reason}") from exc
        except (socket.timeout, TimeoutError) as exc:
            raise SyncthingError(f"请求超时：{path}") from exc
        except OSError as exc:
            raise SyncthingError(f"网络错误：{exc}") from exc

    def _json(self, path: str, method: str = "GET", timeout: float = HTTP_TIMEOUT_S):
        raw = self._request(path, method=method, timeout=timeout)
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SyncthingError(f"响应不是合法 JSON（{path}）：{exc}") from exc

    # ── 具体接口 ────────────────────────────────────────────────────────
    def system_status(self) -> dict:
        return self._json("/rest/system/status")

    def connections(self) -> dict:
        return self._json("/rest/system/connections")

    def config_folders(self) -> list[dict]:
        try:
            data = self._json("/rest/config/folders")
            if isinstance(data, list):
                return data
        except SyncthingError:
            pass
        # 旧版本回退
        cfg = self._json("/rest/system/config")
        folders = cfg.get("folders") or []
        return folders if isinstance(folders, list) else []

    def folder_status(self, folder_id: str) -> dict:
        return self._json(f"/rest/db/status?folder={urllib.parse.quote(folder_id)}")

    def system_errors(self) -> list[str]:
        try:
            data = self._json("/rest/system/error")
        except SyncthingError:
            return []
        errs = data.get("errors") if isinstance(data, dict) else None
        if not isinstance(errs, list):
            return []
        return [str(e) for e in errs if str(e).strip()]

    def shutdown(self) -> None:
        self._request("/rest/system/shutdown", method="POST")

    def restart(self) -> None:
        self._request("/rest/system/restart", method="POST")

    def rescan_all(self) -> None:
        self._request("/rest/db/scan", method="POST")

    def set_pause_all(self, paused: bool) -> None:
        endpoint = "/rest/system/pause" if paused else "/rest/system/resume"
        self._request(endpoint, method="POST")

    def is_reachable(self) -> bool:
        try:
            self.system_status()
            return True
        except SyncthingError:
            return False

    # ── 快照 ────────────────────────────────────────────────────────────
    def snapshot(self) -> Snapshot:
        try:
            status = self.system_status()
        except SyncthingError as exc:
            return Snapshot(reachable=False, last_error=str(exc))

        snap = Snapshot(reachable=True)
        snap.own_id = str(status.get("myID", ""))

        # 版本号在 /rest/system/version，不在 /rest/system/status。
        # 取到后缓存，避免每 2 秒重复请求。
        if not self._version:
            try:
                ver = self._json("/rest/system/version")
                self._version = str(ver.get("version") or ver.get("longVersion") or "")
            except SyncthingError:
                self._version = ""
        snap.version = self._version

        try:
            conns = self.connections()
        except SyncthingError as exc:
            snap.last_error = str(exc)
            conns = {}

        online, total_devices = self._count_devices(conns, snap.own_id)
        snap.devices_online = online
        snap.devices_total = total_devices

        snap.down_bps, snap.up_bps = self._rate(conns)

        try:
            snap.global_errors = self.system_errors()
        except SyncthingError:
            snap.global_errors = []

        try:
            folders_cfg = self.config_folders()
        except SyncthingError as exc:
            snap.last_error = str(exc)
            folders_cfg = []

        paused_flags: list[bool] = []
        for cfg in folders_cfg:
            fid = str(cfg.get("id", ""))
            if not fid:
                continue
            info = FolderInfo(
                id=fid,
                label=str(cfg.get("label") or fid),
                paused=bool(cfg.get("paused")),
            )
            paused_flags.append(info.paused)
            try:
                fs = self.folder_status(fid)
                info.state = str(fs.get("state", "unknown"))
                raw_err = fs.get("errors", 0)
                if isinstance(raw_err, list):
                    info.error_count = len(raw_err)
                    if raw_err:
                        info.message = str(raw_err[0])
                else:
                    try:
                        info.error_count = int(raw_err or 0)
                    except (TypeError, ValueError):
                        info.error_count = 0
                try:
                    info.need_files = int(fs.get("needFiles", 0) or 0)
                except (TypeError, ValueError):
                    info.need_files = 0
                if info.state == "error" and not info.message:
                    info.message = "文件夹处于错误状态"
            except SyncthingError as exc:
                info.state = "error"
                info.error_count = max(info.error_count, 1)
                info.message = str(exc)
                snap.last_error = str(exc)
            snap.folders.append(info)

        snap.all_paused = bool(paused_flags) and all(paused_flags)
        return snap

    def _count_devices(self, conns: dict, own_id: str) -> tuple[int, int]:
        if not isinstance(conns, dict):
            return 0, 0
        raw = conns.get("connections")
        if not isinstance(raw, dict):
            return 0, 0
        online = 0
        total = 0
        for dev_id, detail in raw.items():
            if own_id and dev_id == own_id:
                continue
            total += 1
            if isinstance(detail, dict) and detail.get("connected"):
                online += 1
        return online, total

    def _rate(self, conns: dict) -> tuple[float, float]:
        total = conns.get("total") if isinstance(conns, dict) else None
        if not isinstance(total, dict):
            return 0.0, 0.0
        try:
            cur_in = float(total.get("inBytesTotal", 0) or 0)
            cur_out = float(total.get("outBytesTotal", 0) or 0)
        except (TypeError, ValueError):
            return 0.0, 0.0

        now = time.monotonic()
        if self._prev_time is None:
            self._prev_time, self._prev_in, self._prev_out = now, cur_in, cur_out
            return 0.0, 0.0

        elapsed = max(now - self._prev_time, 1e-6)
        delta_in = max(cur_in - self._prev_in, 0.0)
        delta_out = max(cur_out - self._prev_out, 0.0)

        self._prev_time, self._prev_in, self._prev_out = now, cur_in, cur_out
        return delta_in / elapsed, delta_out / elapsed


def human_rate(bps: float) -> str:
    """把 B/s 格式化成便于阅读的字符串。"""
    if bps < 1024:
        return f"{bps:.0f} B/s"
    if bps < 1024 * 1024:
        return f"{bps / 1024:.1f} KB/s"
    return f"{bps / (1024 * 1024):.1f} MB/s"
