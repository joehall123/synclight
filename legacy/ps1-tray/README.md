# 早期 PowerShell 版（已被取代）

这里是 v1.0.0 之前的手写原型，用 PowerShell + WinForms 画托盘图标，靠 `HKCU\...\Run` 开机启动：

- `StartTray.vbs`：无窗口启动器，用 `powershell.exe -WindowStyle Hidden` 调下面的脚本
- `SyncthingTray.ps1`：读 `config.xml` 拿 GUI 地址与 API Key，按状态换托盘图标，带菜单与启停控制

保留原因：不依赖 Python/PySide6，单机排查 Syncthing 状态时随手就能跑（`powershell -File SyncthingTray.ps1 -Mode status`）。

正式版本已改为 Python + PySide6 并打包成 exe，功能、通知、自检与安装器都在上一级目录，不建议再基于本目录开发。
