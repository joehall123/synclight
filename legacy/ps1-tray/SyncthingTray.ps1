param(
    [string]$SyncthingHome = '',
    [string]$TaskName = 'Syncthing',
    [ValidateSet('gui', 'status', 'icon')]
    [string]$Mode = 'gui'
)

$ErrorActionPreference = 'SilentlyContinue'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

if (-not $SyncthingHome) { $SyncthingHome = Join-Path $env:LOCALAPPDATA 'Syncthing' }

$Script:Colors = @{
    stopped = '#D93025'
    paused  = '#9AA0A6'
    syncing = '#1A73E8'
    waiting = '#F9AB00'
    ready   = '#1E8E3E'
}
$Script:Names = @{
    stopped = 'Syncthing 未运行'
    paused  = '已暂停同步'
    syncing = '正在同步'
    waiting = '运行中 · 等待对端'
    ready   = '运行中 · 空闲'
}

function Xml-Text($node) {
    if ($null -eq $node) { return '' }
    if ($node -is [System.Xml.XmlElement]) { return $node.InnerText }
    return [string]$node
}

function Read-Endpoint {
    $p = Join-Path $SyncthingHome 'config.xml'
    if (-not (Test-Path $p)) { return $null }
    $fs = $null
    try {
        $fs = [System.IO.File]::Open($p, 'Open', 'Read', 'ReadWrite')
        $x = New-Object System.Xml.XmlDocument
        $x.Load($fs)
    } catch { return $null } finally { if ($fs) { $fs.Dispose() } }

    $g = $x.configuration.gui
    if (-not $g) { return $null }

    $addr = (Xml-Text $g.address) -replace '^tcp://', '' -replace '^https?://', ''
    if ($addr -eq 'dynamic' -or -not $addr) { $addr = '127.0.0.1:8384' }
    $addr = $addr -replace '^(0\.0\.0\.0|\[::\]|::1|\*|localhost)(?=:\d+$)', '127.0.0.1'
    if ($addr -notmatch ':\d+$') { $addr = $addr + ':8384' }

    $scheme = 'http'
    if ($g.GetAttribute('tls') -eq 'true') {
        $scheme = 'https'
        [Net.ServicePointManager]::ServerCertificateValidationCallback = { $true }
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    }
    return @{ Base = ('{0}://{1}' -f $scheme, $addr); Key = (Xml-Text $g.apikey) }
}

function Invoke-Api($ep, $path, $method = 'GET') {
    if (-not $ep) { return $null }
    $headers = @{}
    if ($ep.Key) { $headers['X-API-Key'] = $ep.Key }
    try {
        $r = Invoke-WebRequest -UseBasicParsing -Uri ($ep.Base + $path) -Method $method `
            -Headers $headers -TimeoutSec 3
        if ($r.Content) { return ($r.Content | ConvertFrom-Json) }
        return $true
    } catch { return $null }
}

function Test-Running($ep) {
    if (-not $ep) { return $false }
    try {
        Invoke-WebRequest -UseBasicParsing -Uri ($ep.Base + '/rest/noauth/health') -TimeoutSec 2 | Out-Null
        return $true
    } catch { return $false }
}

function Format-Bytes($n) {
    if ($null -eq $n) { $n = 0 }
    $d = [double]$n
    if ($d -lt 1KB) { return ('{0} B' -f [int]$d) }
    if ($d -lt 1MB) { return ('{0:N1} KB' -f ($d / 1KB)) }
    if ($d -lt 1GB) { return ('{0:N1} MB' -f ($d / 1MB)) }
    return ('{0:N2} GB' -f ($d / 1GB))
}

function Get-SyncState($ep) {
    $s = [pscustomobject]@{
        State = 'stopped'; Running = $false; Devices = @(); Folders = @()
        NeedFiles = [long]0; NeedBytes = [long]0; LinkUp = 0; Detail = ''
    }
    if (-not (Test-Running $ep)) {
        $s.Detail = '进程未运行'
        return $s
    }
    $s.Running = $true

    $conns = @{}
    $c = Invoke-Api $ep '/rest/system/connections'
    if ($c -and $c.connections) {
        foreach ($prop in $c.connections.PSObject.Properties) { $conns[$prop.Name] = $prop.Value }
    }

    $selfId = ''
    $sys = Invoke-Api $ep '/rest/system/status'
    if ($sys) { $selfId = [string]$sys.myID }

    $devRaw = Invoke-Api $ep '/rest/config/devices'
    $foldRaw = Invoke-Api $ep '/rest/config/folders'
    $devList = @($devRaw)
    $foldList = @($foldRaw)
    $Script:ApiFail = ($null -eq $sys) -or ($null -eq $devRaw) -or ($null -eq $foldRaw)

    foreach ($d in $devList) {
        if (-not $d) { continue }
        $id = [string]$d.deviceID
        if ($id -eq $selfId -or -not $id) { continue }
        $live = $conns[$id]
        $name = [string]$d.name
        if (-not $name) { $name = $id.Substring(0, 7) }
        $s.Devices += [pscustomobject]@{
            Id = $id
            Name = $name
            Connected = [bool]($live -and $live.connected)
            Paused = [bool]$d.paused
            Transport = if ($live -and $live.type) { [string]$live.type } else { '' }
        }
    }

    foreach ($f in $foldList) {
        if (-not $f) { continue }
        $fid = [string]$f.id
        $st = Invoke-Api $ep ('/rest/db/status?folder=' + [uri]::EscapeDataString($fid))
        $label = [string]$f.label
        if (-not $label) { $label = $fid }
        $s.Folders += [pscustomobject]@{
            Id = $fid
            Label = $label
            State = if ($st) { [string]$st.state } else { 'unknown' }
            NeedFiles = if ($st) { [long]$st.needFiles } else { 0 }
            NeedBytes = if ($st) { [long]$st.needBytes } else { 0 }
            InProgress = if ($st) { [long]$st.inProgressBytes } else { 0 }
            Pct = if ($st) { [int][math]::Ceiling([double]$st.completion) } else { 0 }
            Items = if ($st) { [long]$st.localTotalItems } else { 0 }
            Locals = if ($st) { [long]$st.localBytes } else { 0 }
            Errors = if ($st) { [int]$st.errors } else { 0 }
            Paused = [bool]$f.paused
        }
    }

    $s.NeedFiles = ($s.Folders | Measure-Object -Property NeedFiles -Sum).Sum
    $s.NeedBytes = ($s.Folders | Measure-Object -Property NeedBytes -Sum).Sum
    if (-not $s.NeedFiles) { $s.NeedFiles = 0 }
    if (-not $s.NeedBytes) { $s.NeedBytes = 0 }
    $s.LinkUp = @($s.Devices | Where-Object { $_.Connected }).Count

    $busy = @($s.Folders | Where-Object { $_.InProgress -gt 0 -or $_.State -in 'syncing', 'scanning', 'cleaning' })
    $noPeerFolder = @($s.Folders | Where-Object { $_.Paused })

    if ($s.Devices.Count -gt 0 -and @($s.Devices | Where-Object { -not $_.Paused }).Count -eq 0) {
        $s.State = 'paused'
    } elseif ($noPeerFolder.Count -eq $s.Folders.Count -and $s.Folders.Count -gt 0) {
        $s.State = 'paused'
    } elseif ($busy.Count -gt 0 -or ($s.NeedBytes -gt 0 -and $s.LinkUp -gt 0)) {
        $s.State = 'syncing'
    } elseif ($s.NeedBytes -gt 0 -or $s.LinkUp -eq 0) {
        $s.State = 'waiting'
    } else {
        $s.State = 'ready'
    }

    $s.Detail = '{0} · 在线 {1}/{2} 台 · 待同步 {3} 个 / {4}' -f `
        $Script:Names[$s.State], $s.LinkUp, $s.Devices.Count, $s.NeedFiles, (Format-Bytes $s.NeedBytes)
    if ($Script:ApiFail) { $s.Detail = $s.Detail + ' · 接口读取失败（检查 apikey）' }
    return $s
}

$Script:IconCache = @{}
function New-TrayIcon([string]$state, [int]$frame, [string]$savePng = '') {
    $key = '{0}-{1}' -f $state, $frame
    if ($Script:IconCache.ContainsKey($key) -and -not $savePng) { return $Script:IconCache[$key] }

    $bmp = New-Object System.Drawing.Bitmap 32, 32
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $g.Clear([System.Drawing.Color]::Transparent)

    $c = [System.Drawing.ColorTranslator]::FromHtml($Script:Colors[$state])
    $dark = [System.Drawing.Color]::FromArgb([int]($c.R * 0.55), [int]($c.G * 0.55), [int]($c.B * 0.55))
    $fill = New-Object System.Drawing.SolidBrush $c
    $pen = New-Object System.Drawing.Pen $dark, 2
    $g.FillEllipse($fill, 3, 3, 26, 26)
    $g.DrawEllipse($pen, 3, 3, 26, 26)

    $wb = New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::White)
    $wp = New-Object System.Drawing.Pen ([System.Drawing.Color]::White), 3
    $wp.StartCap = [System.Drawing.Drawing2D.LineCap]::Round
    $wp.EndCap = [System.Drawing.Drawing2D.LineCap]::Round

    switch ($state) {
        'syncing' {
            $wp.Width = 3.5
            $g.DrawArc($wp, 8, 8, 16, 16, ($frame * 90), 200)
        }
        'paused' {
            $g.FillRectangle($wb, 11, 10, 4, 12)
            $g.FillRectangle($wb, 18, 10, 4, 12)
        }
        'stopped' {
            $g.DrawLine($wp, 11, 11, 21, 21)
            $g.DrawLine($wp, 21, 11, 11, 21)
        }
        'waiting' {
            $g.DrawLine($wp, 16, 9, 16, 18)
            $g.FillEllipse($wb, 13, 20, 6, 6)
        }
        'ready' {
            $pts = @(
                (New-Object System.Drawing.PointF(10, 16)),
                (New-Object System.Drawing.PointF(14.5, 21)),
                (New-Object System.Drawing.PointF(22.5, 11))
            )
            $g.DrawLines($wp, $pts)
        }
    }

    $g.Dispose()
    if ($savePng) {
        $bmp.Save($savePng, [System.Drawing.Imaging.ImageFormat]::Png)
        $icon = [System.Drawing.Icon]::FromHandle($bmp.GetHicon())
        $bmp.Dispose()
        $wp.Dispose(); $wb.Dispose(); $pen.Dispose(); $fill.Dispose()
        return $icon
    }
    $icon = [System.Drawing.Icon]::FromHandle($bmp.GetHicon())
    $bmp.Dispose()
    $wp.Dispose(); $wb.Dispose(); $pen.Dispose(); $fill.Dispose()

    $Script:IconCache[$key] = $icon
    return $icon
}

function Stop-Syncthing($ep) {
    if (Test-Running $ep) {
        Invoke-Api $ep '/rest/system/shutdown' 'POST' | Out-Null
        for ($i = 0; $i -lt 20; $i++) {
            Start-Sleep -Milliseconds 400
            if (-not (Get-Process syncthing -ErrorAction SilentlyContinue)) { return $true }
        }
    }
    Get-Process syncthing -ErrorAction SilentlyContinue | Stop-Process -Force
    Start-Sleep -Milliseconds 500
    return (-not (Get-Process syncthing -ErrorAction SilentlyContinue))
}

function Start-Syncthing($ep) {
    if (Test-Running $ep) { return $true }

    $exe = $Script:ExePath
    if (-not $exe -or -not (Test-Path $exe)) {
        $exe = (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue).Actions.Execute
    }
    if (-not $exe -or -not (Test-Path $exe)) {
        $exe = Join-Path $env:USERPROFILE 'syncthing\syncthing.exe'
    }

    if (Test-Path $exe) {
        $Script:ExePath = $exe
        $argList = @('serve', '--no-browser', '--no-restart', ('--home={0}' -f $SyncthingHome))
        Start-Process -FilePath $exe -ArgumentList $argList -WindowStyle Hidden `
            -WorkingDirectory (Split-Path $exe) | Out-Null
    } else {
        try { Start-ScheduledTask -TaskName $TaskName } catch { }
    }

    for ($i = 0; $i -lt 24; $i++) {
        Start-Sleep -Milliseconds 500
        if (Test-Running $ep) { return $true }
    }
    return (Test-Running $ep)
}

if ($Mode -eq 'icon') {
    $out = Join-Path $env:TEMP 'syncthing-tray-icons'
    New-Item -ItemType Directory -Force -Path $out | Out-Null
    foreach ($st in @($Script:Colors.Keys)) {
        $f = if ($st -eq 'syncing') { 1 } else { 0 }
        $path = Join-Path $out ("{0}.png" -f $st)
        New-TrayIcon $st $f $path | Out-Null
        Write-Output $path
    }
    exit 0
}

if ($Mode -eq 'status') {
    $s = Get-SyncState (Read-Endpoint)
    Write-Output $s.Detail
    foreach ($f in $s.Folders) {
        Write-Output ('  [{0}] {1}  待传 {2} 个 / {3}  进度 {4}%  本地 {5} 项 / {6}  错误 {7}' -f `
                $f.Id, $f.State, $f.NeedFiles, (Format-Bytes $f.NeedBytes), $f.Pct, $f.Items, (Format-Bytes $f.Locals), $f.Errors)
    }
    foreach ($d in $s.Devices) {
        $mark = if ($d.Paused) { '已暂停' } elseif ($d.Connected) { '在线' } else { '离线' }
        Write-Output ('  设备 {0}: {1}  {2}' -f $d.Name, $mark, $d.Transport)
    }
    exit 0
}

$Script:Mutex = New-Object System.Threading.Mutex($false, ('Local\SyncthingTray_{0}' -f $env:USERNAME))
if (-not $Script:Mutex.WaitOne(0, $false)) { exit 0 }

$Script:Endpoint = Read-Endpoint
$Script:State = Get-SyncState $null
$Script:PrevState = 'stopped'
$Script:Frame = 0
$Script:EndpointAge = 99
$Script:Win = $null

$proc0 = Get-Process syncthing -ErrorAction SilentlyContinue | Where-Object { $_.Path } | Select-Object -First 1
if ($proc0) { $Script:ExePath = $proc0.Path }

function Show-Balloon($text, $kind = 'Info') {
    $ni.BalloonTipTitle = 'Syncthing'
    $ni.BalloonTipText = $text
    $ni.ShowBalloonTip(2500, 'Syncthing', $text, [System.Windows.Forms.ToolTipIcon]$kind)
}
function Open-Panel {
    if ($Script:Endpoint) {
        Start-Process $Script:Endpoint.Base | Out-Null
    } else {
        Show-Balloon '读不到 Syncthing 配置，无法打开面板' 'Error'
    }
}
function Wait-Cursor([bool]$on) {
    if ($on) { [System.Windows.Forms.Cursor]::Current = [System.Windows.Forms.Cursors]::WaitCursor }
    else { [System.Windows.Forms.Cursor]::Current = [System.Windows.Forms.Cursors]::Default }
    [System.Windows.Forms.Application]::DoEvents()
}

function Refresh-State {
    if ($Script:EndpointAge -ge 20 -or -not $Script:Endpoint) {
        $Script:Endpoint = Read-Endpoint
        $Script:EndpointAge = 0
    }
    $Script:EndpointAge++
    $Script:State = Get-SyncState $Script:Endpoint

    if ($Script:State.State -ne $Script:PrevState) {
        if ($Script:PrevState -eq 'stopped' -and $Script:State.Running) {
            Show-Balloon $Script:State.Detail
        } elseif (-not $Script:State.Running) {
            Show-Balloon 'Syncthing 进程已退出' 'Error'
        }
        $Script:PrevState = $Script:State.State
        Update-Menu
    }
    Repaint
    Update-Window
}

function Repaint {
    $ni.Icon = New-TrayIcon $Script:State.State $Script:Frame
    $ni.Text = ('Syncthing: {0}' -f $Script:State.Detail)
}

function Toggle-Pause {
    if (-not (Test-Running $Script:Endpoint)) { Show-Balloon 'Syncthing 未在运行' 'Error'; return }
    if ($Script:State.State -eq 'paused') {
        Invoke-Api $Script:Endpoint '/rest/system/resume' 'POST' | Out-Null
        Show-Balloon '已恢复同步'
    } else {
        Invoke-Api $Script:Endpoint '/rest/system/pause' 'POST' | Out-Null
        Show-Balloon '已暂停同步，恢复前不会传输任何文件' 'Warning'
    }
    Refresh-State
}

function Toggle-Process {
    Wait-Cursor $true
    if (Test-Running $Script:Endpoint) {
        if (Stop-Syncthing $Script:Endpoint) { Show-Balloon 'Syncthing 已停止' 'Error' }
        else { Show-Balloon '停止失败：进程仍在运行' 'Error' }
    } else {
        if (-not $Script:Endpoint) { $Script:Endpoint = Read-Endpoint }
        if (Start-Syncthing $Script:Endpoint) { Show-Balloon 'Syncthing 已启动' }
        else { Show-Balloon '启动失败，请确认 syncthing.exe 路径' 'Error' }
    }
    Wait-Cursor $false
    Refresh-State
}

$ni = New-Object System.Windows.Forms.NotifyIcon
$ni.Icon = New-TrayIcon 'stopped' 0
$ni.Text = 'Syncthing 状态加载中…'
$ni.Visible = $true

$cms = New-Object System.Windows.Forms.ContextMenuStrip
function New-Menu($name, $text, $body, [bool]$enabled = $true) {
    $item = New-Object System.Windows.Forms.ToolStripMenuItem $text
    $item.Enabled = $enabled
    if ($body) {
        $item.add_Click({ Stop-Ui; & $body; Start-Ui }.GetNewClosure())
    }
    $cms.Items.Add($item) | Out-Null
    Set-Variable -Name $name -Value $item -Scope Script
    return $item
}
function Stop-Ui { Wait-Cursor $true }
function Start-Ui { Wait-Cursor $false }

New-Menu 'MiHeader' '状态加载中' $null $false
$cms.Items.Add((New-Object System.Windows.Forms.ToolStripSeparator)) | Out-Null
New-Menu 'MiShow' '显示状态窗口' { Show-Main }
New-Menu 'MiPanel' '打开同步面板' { Open-Panel }
$cms.Items.Add((New-Object System.Windows.Forms.ToolStripSeparator)) | Out-Null
New-Menu 'MiPause' '暂停全部同步' { Toggle-Pause }
New-Menu 'MiProc' '启动 Syncthing' { Toggle-Process }
$cms.Items.Add((New-Object System.Windows.Forms.ToolStripSeparator)) | Out-Null
New-Menu 'MiQuit' '退出托盘（不影响同步）' { [System.Windows.Forms.Application]::ExitThread() }
$ni.ContextMenuStrip = $cms

function Update-Menu {
    $s = $Script:State
    $Script:MiHeader.Text = $s.Detail
    if ($s.State -eq 'paused') { $Script:MiPause.Text = '恢复全部同步' } else { $Script:MiPause.Text = '暂停全部同步' }
    $Script:MiPause.Enabled = $s.Running
    if ($s.Running) { $Script:MiProc.Text = '停止 Syncthing' } else { $Script:MiProc.Text = '启动 Syncthing' }
    $Script:MiPanel.Enabled = $s.Running
}

$form = New-Object System.Windows.Forms.Form
$form.Text = 'Syncthing 状态'
$form.FormBorderStyle = 'FixedDialog'
$form.MaximizeBox = $false
$form.MinimizeBox = $false
$form.ShowInTaskbar = $false
$form.TopMost = $true
$form.Size = New-Object System.Drawing.Size(320, 300)
$form.StartPosition = 'CenterScreen'
$form.BackColor = [System.Drawing.Color]::White

$lblTop = New-Object System.Windows.Forms.Label
$lblTop.SetBounds(14, 12, 280, 26)
$lblTop.Font = New-Object System.Drawing.Font('Microsoft YaHei UI', 12, [System.Drawing.FontStyle]::Bold)
$lblTop.Text = '…'
$form.Controls.Add($lblTop)

$lblInfo = New-Object System.Windows.Forms.Label
$lblInfo.SetBounds(14, 44, 290, 180)
$lblInfo.Font = New-Object System.Drawing.Font('Consolas', 9)
$lblInfo.Text = ''
$form.Controls.Add($lblInfo)

$btnPause = New-Object System.Windows.Forms.Button
$btnPause.SetBounds(12, 228, 92, 30)
$btnPause.Text = '暂停同步'
$btnPause.add_Click({ Toggle-Pause })
$form.Controls.Add($btnPause)

$btnProc = New-Object System.Windows.Forms.Button
$btnProc.SetBounds(112, 228, 92, 30)
$btnProc.Text = '停止程序'
$btnProc.add_Click({ Toggle-Process })
$form.Controls.Add($btnProc)

$btnPanel = New-Object System.Windows.Forms.Button
$btnPanel.SetBounds(212, 228, 92, 30)
$btnPanel.Text = '打开面板'
$btnPanel.add_Click({ Open-Panel })
$form.Controls.Add($btnPanel)

$form.add_FormClosing({ param($sender, $e) $e.Cancel = $true; $sender.Hide() })
$Script:Win = $form

function Update-Window {
    if (-not $Script:Win.Visible) { return }
    $s = $Script:State
    $lblTop.Text = $Script:Names[$s.State]
    $lblTop.ForeColor = [System.Drawing.ColorTranslator]::FromHtml($Script:Colors[$s.State])

    $lines = New-Object System.Collections.Generic.List[string]
    $lines.Add(('{0} · 在线 {1}/{2} 台' -f $Script:Names[$s.State], $s.LinkUp, $s.Devices.Count))
    foreach ($f in $s.Folders) {
        $lines.Add('')
        $lines.Add(('◆ {0}' -f $f.Label))
        if ($f.NeedBytes -gt 0) {
            $lines.Add(('   待传 {0} 个 · {1} · {2}%' -f $f.NeedFiles, (Format-Bytes $f.NeedBytes), $f.Pct))
        } else {
            $lines.Add(('   已是最新 · {0} 项 / {1}' -f $f.Items, (Format-Bytes $f.Locals)))
        }
        if ($f.Errors -gt 0) { $lines.Add(('   ! {0} 个错误' -f $f.Errors)) }
    }
    if ($s.Devices.Count -gt 0) {
        $lines.Add('')
        foreach ($d in $s.Devices) {
            $mark = if ($d.Paused) { '已暂停' } elseif ($d.Connected) { '在线' } else { '离线' }
            $lines.Add(('- {0}  {1}' -f $d.Name, $mark))
        }
    }
    $Script:Win.lblInfo.Text = ($lines -join [Environment]::NewLine)
    if ($s.State -eq 'paused') { $Script:Win.btnPause.Text = '恢复同步' } else { $Script:Win.btnPause.Text = '暂停同步' }
    $Script:Win.btnPause.Enabled = $s.Running
    $Script:Win.btnPanel.Enabled = $s.Running
    if ($s.Running) { $Script:Win.btnProc.Text = '停止程序' } else { $Script:Win.btnProc.Text = '启动程序' }
}

function Show-Main {
    $Script:Win.Show()
    $Script:Win.BringToFront()
    $Script:Win.Activate()
    Update-Window
}

$ni.add_MouseDoubleClick({ Show-Main }.GetNewClosure())
$ni.add_BalloonTipClicked({ Show-Main }.GetNewClosure())

$timerStatus = New-Object System.Windows.Forms.Timer
$timerStatus.Interval = 3000
$timerStatus.Add_Tick({ Refresh-State }.GetNewClosure())
$timerStatus.Start()

$timerAnim = New-Object System.Windows.Forms.Timer
$timerAnim.Interval = 400
$timerAnim.Add_Tick({
    if ($Script:State.State -eq 'syncing') {
        $Script:Frame = ($Script:Frame + 1) % 4
        Repaint
    }
}.GetNewClosure())
$timerAnim.Start()

Refresh-State

[System.Windows.Forms.Application]::Run((New-Object System.Windows.Forms.ApplicationContext))

$timerStatus.Stop()
$timerAnim.Stop()
$ni.Visible = $false
$ni.Dispose()
$cms.Dispose()
$Script:Win.Dispose()
foreach ($ic in @($Script:IconCache.Values)) { $ic.Dispose() }
$Script:Mutex.ReleaseMutex()
$Script:Mutex.Dispose()
