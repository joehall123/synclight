#!/usr/bin/env python3
# build.py —— 在 macOS 上交叉构建 Win32 C++ 一体化安装包
#
# 依赖：brew install mingw-w64
# 前提：上级目录有 SyncLight_v1.1.0.exe 与升级说明（根目录或 docs/ 均可）；
#       本目录有 assets/app.ico、installer.manifest、zlib/（inflate 子集）
# 产物：上级目录/SyncLight_一体化安装包_v1.1.0.exe
#
# 流程：压缩 payload(zlib) → 生成清单与 RC → windres →
#       先编卸载器（无 payload）→ 再编安装器（内嵌 payload + 卸载器）
import hashlib
import os
import shutil
import struct
import subprocess
import sys
import urllib.request
import zipfile
import zlib

SRC = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SRC)
BUILD = os.path.join(SRC, "build")
PAY = os.path.join(SRC, "payload")

def _tool(*names: str) -> str:
    """按顺序取第一个在 PATH 里找得到的工具名。

    macOS 交叉工具链用带前缀名（x86_64-w64-mingw32-g++），
    Windows 上的 WinLibs 只有无前缀名（g++），两种都要兼容。
    """
    for n in names:
        if shutil.which(n):
            return n
    return names[0]   # 都没找到：返回带前缀名，后续 run() 报错，错误信息更明确


CXX = _tool("x86_64-w64-mingw32-g++", "g++")
CC = _tool("x86_64-w64-mingw32-gcc", "gcc")
WINDRES = _tool("x86_64-w64-mingw32-windres", "windres")

ST_VERSION = "2.1.7"
ST_SHA256 = "3ce7da770f546a8d02b65b2e7ee31f2a3b8b7c3f990ede045590cca4172ecfe1"
TRAY = "SyncLight_v1.1.0.exe"
NOTE = "SyncLight_v1.1.0_升级说明.txt"
OUT_NAME = "SyncLight_一体化安装包_v1.1.0.exe"

# (资源ID, 文件名) —— 与 installer.cpp 的 RES_MANIFEST=1000 / RES_UNINSTALLER=2000 不冲突
FILES = [
    (1001, TRAY),
    (1002, "syncthing.exe"),
    (1003, "Syncthing-LICENSE.txt"),
    (1004, "Syncthing-AUTHORS.txt"),
    (1005, NOTE),
]

ZLIB_OBJS = ["adler32", "crc32", "inflate", "inffast", "inftrees", "uncompr", "zutil"]

LIBS = ["-lgdi32", "-luser32", "-lshell32", "-ladvapi32",
        "-lcomctl32", "-lole32", "-lbcrypt", "-luuid"]


def run(cmd):
    print("+", " ".join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, cwd=SRC)


def locate(name: str) -> str:
    """在工程根与 docs/ 下查找构建输入，找不到直接报错（不静默跳过）。"""
    for base in (ROOT, os.path.join(ROOT, "docs")):
        p = os.path.join(base, name)
        if os.path.isfile(p):
            return p
    sys.exit(f"缺少构建输入：{name}\n已查找过：{ROOT}\\ 与 {ROOT}\\docs\\")


def ensure_payload():
    os.makedirs(PAY, exist_ok=True)
    shutil.copy2(locate(TRAY), PAY)
    shutil.copy2(locate(NOTE), PAY)
    if not os.path.exists(os.path.join(PAY, "syncthing.exe")):
        print(f"下载 Syncthing v{ST_VERSION}（Windows amd64）...", flush=True)
        zpath = os.path.join(BUILD, "syncthing.zip")
        urllib.request.urlretrieve(
            f"https://github.com/syncthing/syncthing/releases/download/"
            f"v{ST_VERSION}/syncthing-windows-amd64-v{ST_VERSION}.zip", zpath)
        got = hashlib.sha256(open(zpath, "rb").read()).hexdigest()
        if got != ST_SHA256:
            sys.exit(f"SHA256 不符：{got}")
        with zipfile.ZipFile(zpath) as z:
            prefix = f"syncthing-windows-amd64-v{ST_VERSION}/"
            for src, dst in [("syncthing.exe", "syncthing.exe"),
                             ("LICENSE.txt", "Syncthing-LICENSE.txt"),
                             ("AUTHORS.txt", "Syncthing-AUTHORS.txt")]:
                with z.open(prefix + src) as f, open(os.path.join(PAY, dst), "wb") as out:
                    shutil.copyfileobj(f, out)


def compress_payload():
    entries = []
    for rid, name in FILES:
        data = open(os.path.join(PAY, name), "rb").read()
        blob = zlib.compress(data, 9)
        open(os.path.join(BUILD, f"blob_{rid}.bin"), "wb").write(blob)
        nb = name.encode("utf-16-le")
        entries.append(struct.pack("<II", rid, len(name)) + nb +
                       struct.pack("<QQ", len(data), len(blob)) +
                       hashlib.sha256(data).digest())
        print(f"  {name}: {len(data)} -> {len(blob)} 字节", flush=True)
    manifest = struct.pack("<II", 0x31425453, len(entries)) + b"".join(entries)
    open(os.path.join(BUILD, "manifest.bin"), "wb").write(manifest)


def _rc_path(p) -> str:
    """RC 文件里的路径一律写成正斜杠。

    windres 会把反斜杠当转义符解析：Windows 路径 "...\\installer\\build\\x.bin"
    里的 \\b 会变成退格符，最终报 "can't open file ...installeruild/x.bin"。
    在 macOS 上路径本来就没有反斜杠，所以这个坑只在 Windows 上暴露。
    """
    return str(p).replace("\\", "/")


def write_rc(path, desc, orig_name, with_payload, uninst=None):
    src = _rc_path(SRC)
    build = _rc_path(BUILD)
    lines = [
        '#pragma code_page(65001)',
        f'1 ICON "{src}/assets/app.ico"',
        f'1 24 "{src}/installer.manifest"',
        f'1000 RCDATA "{build}/manifest.bin"',
    ]
    if with_payload:
        for rid, _ in FILES:
            lines.append(f'{rid} RCDATA "{build}/blob_{rid}.bin"')
        lines.append(f'2000 RCDATA "{_rc_path(uninst)}"')
    lines += [
        '1 VERSIONINFO',
        'FILEVERSION 1,1,0,0',
        'PRODUCTVERSION 1,1,0,0',
        'FILEOS 0x40004L',
        'FILETYPE 0x1L',
        'FILESUBTYPE 0x0L',
        'BEGIN',
        '  BLOCK "StringFileInfo"',
        '  BEGIN',
        '    BLOCK "080404b0"',
        '    BEGIN',
        f'      VALUE "FileDescription", "{desc}"',
        '      VALUE "FileVersion", "1.1.0.0"',
        '      VALUE "ProductName", "SyncLight 一体化安装包"',
        '      VALUE "ProductVersion", "1.1.0"',
        '      VALUE "LegalCopyright", "SyncLight项目"',
        f'      VALUE "OriginalFilename", "{orig_name}"',
        '    END',
        '  END',
        '  BLOCK "VarFileInfo"',
        '  BEGIN',
        '    VALUE "Translation", 0x0804, 1200',
        '  END',
        'END',
    ]
    open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n")


def link(rc, out, extra_defines=()):
    res = rc.replace(".rc", ".res")
    run([WINDRES, rc, "-O", "coff", "-o", res])
    run([CXX, "-std=c++17", "-O2", "-s", "-static", "-municode", "-mwindows",
         "-Wall", "-Wextra", "-Izlib", *extra_defines,
         "installer.cpp", "payload.cpp",
         *[f"build/{n}.o" for n in ZLIB_OBJS], res,
         "-o", out, *LIBS])


def main():
    os.makedirs(BUILD, exist_ok=True)
    ensure_payload()
    compress_payload()
    for n in ZLIB_OBJS:
        run([CC, "-O2", "-c", f"zlib/{n}.c", "-o", f"build/{n}.o"])

    write_rc(os.path.join(BUILD, "uninstall.rc"),
             "SyncLight 卸载程序", "uninstall.exe", with_payload=False)
    link("build/uninstall.rc", "build/uninstall.exe", ["-DBUILD_UNINSTALLER"])

    write_rc(os.path.join(BUILD, "install.rc"),
             "SyncLight v1.1.0 + Syncthing v2.1.7 (Windows x64) 一体化安装包",
             OUT_NAME, with_payload=True, uninst=os.path.join(BUILD, "uninstall.exe"))
    link("build/install.rc", "build/installer.exe")

    dst = os.path.join(ROOT, OUT_NAME)
    shutil.copy2(os.path.join(BUILD, "installer.exe"), dst)
    print(f"完成：{dst}（{os.path.getsize(dst)} 字节）", flush=True)


if __name__ == "__main__":
    main()