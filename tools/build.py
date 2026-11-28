"""一键构建：源码自检 → UI 冒烟 → 打包 → 产物核对。

    python tools/build.py            # 全流程
    python tools/build.py --fast     # 跳过 UI 冒烟
    python tools/build.py --no-pack  # 只跑测试不打包

把构建逻辑放在 Python 里而不是 .bat，是因为工程路径含中文，
bat 在 GBK/UTF-8 之间容易乱码，Python 源文件统一 UTF-8 无此问题。
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.constants import APP_FILE_STEM, APP_VERSION  # noqa: E402

DIST = ROOT / "dist"
WORK = ROOT / "build" / "pyi"
EXE = DIST / f"{APP_FILE_STEM}_v{APP_VERSION}.exe"


def step(n: int, total: int, title: str) -> None:
    print(f"\n[{n}/{total}] {title}")
    print("-" * 56)


def run(cmd: list[str], cwd: Path = ROOT) -> int:
    print("  $ " + " ".join(cmd))
    proc = subprocess.run(cmd, cwd=str(cwd))
    return proc.returncode


def main() -> int:
    args = set(sys.argv[1:])
    fast = "--fast" in args
    no_pack = "--no-pack" in args
    total = 3 if (fast or no_pack) else 4
    idx = 0

    idx += 1
    step(idx, total, "源码自检")
    if run([sys.executable, "main.py", "--selftest"]) != 0:
        print("\n[失败] 源码自检未通过，构建中止")
        return 1

    if not fast:
        idx += 1
        step(idx, total, "UI 冒烟测试")
        if run([sys.executable, "tests/ui_check.py"]) != 0:
            print("\n[失败] UI 冒烟测试未通过，构建中止")
            return 1

    if no_pack:
        print("\n[完成] 已跳过打包")
        return 0

    idx += 1
    step(idx, total, "生成 exe 图标")
    if run([sys.executable, "tools/make_ico.py"]) != 0:
        print("\n[失败] 图标生成失败")
        return 1

    idx += 1
    step(idx, total, "打包")
    if DIST.exists():
        for old in DIST.glob("*.exe"):
            old.unlink()
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "build_exe.spec",
        "--noconfirm",
        f"--workpath={WORK}",
        f"--distpath={DIST}",
    ]
    if run(cmd) != 0:
        print("\n[失败] 打包失败")
        return 1

    if not EXE.is_file():
        print(f"\n[失败] 未找到预期产物：{EXE}")
        return 1

    size_mb = EXE.stat().st_size / (1024 * 1024)
    print(f"\n[完成] {EXE.name}  {size_mb:.2f} MB")
    print(f"       路径：{EXE}")
    print("\n下一步：运行 exe 的 --selftest 验证产物（GUI 程序须用")
    print("        Start-Process -Wait -PassThru 取退出码）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
