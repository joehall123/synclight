# SyncLight —— Windows 托盘版 Syncthing 状态灯

> **命名说明**：本项目与 Martchus 的 [Syncthing Tray](https://github.com/Martchus/syncthingtray)（Qt/C++ 项目）**没有任何关系** —— 代码、作者、许可全都不同。
> v1.0.0 曾用名「Syncthing 托盘 / SyncthingTray」，因与之重名容易混淆，v1.1.0 起更名 **SyncLight**。

在 Windows 系统托盘里给 [Syncthing](https://syncthing.net/) 装一盏状态灯：同步完没有、设备在不在线、哪个文件夹报错了，一眼就能看到，不用再去开网页。

托盘本身**不接管、不修改** Syncthing 的配置，只通过本机官方 REST API 读取状态、发送启停指令。

- 系统要求：Windows 10 / 11 64 位（无需管理员权限）
- 当前版本：v1.1.0（内置 Syncthing v2.1.7 Windows x64 官方原版）
- 上一版 v1.0.0 名为「Syncthing 托盘」，功能相同，仅更名并重置数据目录

## 下载安装

到 [Releases](https://github.com/joehall123/synclight/releases/latest) 下载，二选一：

| 文件 | 适用场景 |
|---|---|
| `SyncLight-Setup-v1.1.0.exe`（约 61 MB，**推荐**） | 全新机器，一次装好「托盘 + Syncthing」两样东西 |
| `SyncLight-v1.1.0.exe`（约 45 MB） | 已经装好 Syncthing 2.x，只想要托盘 |

### 一体化安装包

1. 双击 `SyncLight-Setup-v1.1.0.exe`。
   SmartScreen 提示「已保护你的电脑」时，点「更多信息」→「仍要运行」（安装包未做数字签名，属正常现象）。
2. 一路下一步。组件页四个勾默认全开，建议保持：主程序、桌面快捷方式、开机自动启动托盘、开机自动启动同步（Syncthing）。
3. 点完成。同步服务会在后台启动，托盘图标出现。

默认安装位置：`C:\Users\<用户名>\AppData\Local\Programs\Syncthing\`

装完只是「程序就绪」。要同步原来的文件夹，还得在 Web 界面（`http://127.0.0.1:8384`）里添加远程设备（两台互填设备 ID），再添加或接受共享文件夹。设备 ID 在「操作 → 显示 ID」。

### 只装托盘

把 `SyncLight-v1.1.0.exe` 放到任意目录双击即可。托盘按以下顺序找 Syncthing：

1. 环境变量 `SYNCTHING_EXE`
2. 与托盘 exe 同目录
3. `%LOCALAPPDATA%\Programs\Syncthing\syncthing.exe`
4. 系统 `PATH`

找不到就是灰灯，菜单里点「启动 Syncthing」也起不来——那就先确认 Syncthing 装好没有。

## 状态图标

| 图标 | 含义 | 触发条件 |
|---|---|---|
| 绿 · 双箭头 | 已同步 | 所有文件夹无待传项，所有设备在线 |
| 蓝 · 双箭头 | 同步中 | 有文件夹处于 syncing / scanning，或有待传文件 |
| 黄 · 感叹号 | 设备离线 | 已配置的设备中有未连接的 |
| 红 · 叉 | 文件夹报错 | 文件夹 errors 非空，或全局错误列表非空 |
| 灰 · 双竖杠 | 未运行 | 进程没起，或 API 连不上 |

判定优先级 **报错 > 离线 > 同步中 > 正常**，取最高一档，所以红色永远盖过黄色、黄色永远盖过蓝色，不会出现「一边报错一边显示已同步」的假象。

状态从正常掉进红色或黄色、以及恢复时，会各弹一条系统通知，不用一直盯着图标。

## 操作

- **左键单击**：弹出菜单（右键同样可用）
- **双击**：打开 Syncthing 网页界面（等同于菜单第一项）
- **鼠标悬停**：显示版本、状态、在线设备数、实时上下行速率、第一个异常文件夹

菜单项：

| 项 | 说明 |
|---|---|
| 打开 Web 界面 | 浏览器打开 Syncthing GUI，未运行时置灰 |
| 启动 / 停止 Syncthing | 按当前状态动态切换；停止走 API 优雅关闭，失败才回退到结束进程 |
| 开机自启动 | 写 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` 下的 `SyncLight` 值，与「Windows 设置 → 启动」里的条目一致，勾上即生效 |
| 关于 | 版本说明 |
| 退出托盘 | **只关托盘，Syncthing 继续运行** |

> 退出托盘 ≠ 停止同步。要停同步请用菜单里的「停止 Syncthing」。

命令行参数：

| 参数 | 作用 |
|---|---|
| 无 | 正常启动 |
| `--autostart` | 开机自启模式，跳过首次运行说明 |
| `--selftest` | 无界面自检，结果写入 `logs/selftest.txt`，退出码 0 为通过 |
| `--about` | 只弹说明后退出 |

## 文件与路径

| 内容 | 位置 |
|---|---|
| Syncthing 配置（只读 `apikey` 与 GUI 地址） | `%LOCALAPPDATA%\Syncthing\config.xml` |
| 本工具数据 | `%LOCALAPPDATA%\SyncLight\` |
| ├ 运行日志（1 MB × 3 滚动） | `logs\tray.log` |
| ├ 最近一次自检结果 | `logs\selftest.txt` |
| └ 菜单勾选素材（运行时生成） | `assets\` |

状态刷新间隔 2 秒。程序只读 API Key 用于本机通信，不联网上传任何数据。

> 从 v1.0.0 升级：数据目录由 `%LOCALAPPDATA%\SyncthingTray\` 变为 `%LOCALAPPDATA%\SyncLight\`，旧目录只剩日志与缓存，可直接删除；首次启动会重新弹一次使用说明，属正常现象。

## 从源码运行

```powershell
pip install -r requirements.txt      # PySide6
python main.py
```

构建（自检 → UI 冒烟 → 图标 → 打包）：

```powershell
python tools/build.py     # 或双击 构建.bat
```

其他常用命令：

```powershell
python main.py --selftest      # 无界面自检
python tests/ui_check.py       # UI 冒烟测试
python tools/preview_ui.py     # 生成 UI 预览图 build/preview_*.png
python tools/make_ico.py       # 生成 exe 图标
python -m PyInstaller build_exe.spec --noconfirm --workpath build/pyi --distpath dist
```

## 构建一体化安装包

`installer/` 是原生 Win32 C++ 安装器（不依赖 PowerShell 或第三方安装框架），在 macOS 上交叉编译：

```bash
brew install mingw-w64
cd installer && python build.py
```

流程：zlib 压缩 payload → 生成清单与 RC → windres → 先编卸载器（无 payload）→ 再编安装器（内嵌 payload + 卸载器）。释放文件时逐个做 SHA256 校验，Syncthing 使用官方 SHA256（`3ce7da77…2ecfe1`），二进制未做任何修改。

构建输入查找顺序：工程根 → `docs/`（`SyncLight_v1.1.0.exe` 与 `SyncLight_v1.1.0_升级说明.txt` 放在任一处均可），缺失时直接报错，不会静默产出残缺安装包。

## 目录结构

```
synclight/
├── main.py               # 入口：参数解析、单实例、托盘启动
├── src/                  # api.py（REST 与代理绕过）、tray.py（图标与菜单）、icons.py（QPainter 画图标）
├── assets/app.ico        # exe 图标
├── tests/ui_check.py     # UI 冒烟
├── tools/                # build.py、make_ico.py、preview_ui.py、make_source_zip.py
├── installer/            # Win32 C++ 安装器源码 + 内置 zlib
├── docs/                 # 安装包说明、升级说明、开发说明（设计决策与踩坑记录）
└── legacy/ps1-tray/      # 早期 PowerShell + 托盘脚本原型（已被 Python 版取代）
```

## 已知限制

- 只支持本机 Syncthing（`127.0.0.1:8384`）。要连远程实例需改 `src/constants.py` 的 `API_BASE`。
- 菜单只有精简五项，不含单文件夹暂停、单次重扫等操作，这些请去网页界面。
- 绿/蓝两态图标形状相同，仅颜色区分（16 px 下形状细节承载不了更多信息）。

## 常见问题

**图标一直灰色？** 先看 Syncthing 进程在不在。进程在但仍灰，多半是系统代理拦了回环地址——本工具已用 `ProxyHandler({})` 绕过代理，若自行改过代码需保留这段。

**杀软/浏览器报风险？** 托盘与安装包都没有数字签名，PyInstaller 产物被误报是常见现象，添加信任即可。

**升级会不会丢配置？** 直接再跑一遍安装包。会先提示关闭正在运行的程序，配置、设备配对、同步文件夹全部保留。

**卸载会删同步文件吗？** 不会。卸载默认保留配置与索引（设备身份不丢，重装还是原来那台设备）；是否删除配置会在卸载时单独问一次。同步文件夹里的文件永远不动。

**这和 Syncthing Tray 有什么区别？** 没关系，是两个项目。SyncLight 是 Python + PySide6 写的轻量托盘（约 1700 行，5 个状态图标、5 个菜单项），只做本机状态显示与启停；Martchus 的 Syncthing Tray 是 Qt/C++ 的大型项目，还带 KDE Plasma 插件、Dolphin 集成、命令行工具和 Android 应用。要功能齐全选后者，要一个安静的小状态灯选本项目。

## 第三方组件与许可

- Syncthing v2.1.7：MPL-2.0，随安装包分发的是官方 Windows x64 原版，未修改。
- PySide6 / Qt：LGPL-3.0（动态链接，可替换）。
- zlib：zlib License（`installer/zlib/`）。

本仓库源码目前未附开源许可文件，默认保留所有权利；如需转载或二次分发请先联系作者。
