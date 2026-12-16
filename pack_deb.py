#!/usr/bin/env python3
"""在任意平台上打出一个合法 .deb（Windows 也能跑）。

为什么不用 build-deb.sh：
  那套依赖 dpkg-deb，只能在 Debian/WSL 里跑。但 .deb 的格式其实很简单——
  ar 归档里塞三个成员：debian-binary、control.tar.gz、data.tar.gz。
  纯 Python 就能拼出来，dpkg 装的时候一样认。

用法：
    python pack_deb.py                 # 产出 dist/zerotuner_0.1.0_arm64.deb
    python pack_deb.py --verify        # 顺便把包内清单打印出来核对
"""
import argparse
import gzip
import hashlib
import io
import os
import subprocess
import sys
import tarfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))

PKG = "zerotuner"
APP_DIR = "./opt/zerotuner"        # data.tar 里必须用相对路径
VERSION_DEFAULT = "0.1.0"

CONTROL = """Package: {pkg}
Version: {version}
Section: sound
Priority: optional
Architecture: {arch}
Depends: python3, python3-pil, python3-numpy, alsa-utils
Maintainer: abbbel <abbbel@local>
Installed-Size: {size}
Description: Guitar and ukulele tuner for CardputerZero
 Chromatic-style string tuner drawn straight to fbdev. Detects pitch with YIN,
 shows the nearest string, cents deviation and a needle gauge, and can play
 reference tones. Supports guitar, ukulele and bass presets.
"""


# --------------------------------------------------------------------- tar
def _tar_gz(entries):
    """entries: [(tar 内路径, bytes, 权限, mtime)]"""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.GNU_FORMAT) as tf:
        for path, data, mode, mtime in entries:
            ti = tarfile.TarInfo(path)
            ti.size = len(data)
            ti.mode = mode
            ti.mtime = int(mtime)
            ti.uid = ti.gid = 0
            ti.uname = ti.gname = "root"
            tf.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def _ar(members):
    """标准 ar 归档（.deb 就是它）。每个成员头 60 字节。"""
    out = bytearray(b"!<arch>\n")
    for name, data in members:
        if len(data) % 2:                       # ar 要求 2 字节对齐
            pad = 1
        else:
            pad = 0
        header = ("%-16s%-12s%-6s%-6s%-8s%-10s`\n"
                  % (name, int(time.time()), 0, 0, "100644", len(data))).encode("ascii")
        assert len(header) == 60, len(header)
        out += header
        out += data
        if pad:
            out += b"\n"
    return bytes(out)


# ---------------------------------------------------------------- 收集文件
def _collect(src_root, dst_prefix, skip_dirs=(), skip_ext=(".pyc",)):
    """把本地目录变成 data.tar 条目（保持相对路径）。"""
    entries = []
    for root, dirs, files in os.walk(src_root):
        dirs[:] = [d for d in dirs if d not in skip_dirs and d != "__pycache__"]
        for name in files:
            if name.endswith(skip_ext):
                continue
            full = os.path.join(root, name)
            rel = os.path.relpath(full, src_root).replace("\\", "/")
            with open(full, "rb") as f:
                data = f.read()
            # 一律 644：Windows 上 os.access(X_OK) 恒为 True，不能拿它判断。
            # 真正需要可执行的只有 /usr/bin 下那个启动器，单独设 755。
            entries.append(("%s/%s" % (dst_prefix, rel), data, 0o644, os.path.getmtime(full)))
    return entries


def build(version, arch, out_dir):
    mtime = time.time()
    entries = []

    # 程序本体：/opt/zerotuner
    entries += _collect(os.path.join(HERE, "main.py"), APP_DIR) if False else []
    for item, prefix in (("main.py", APP_DIR), ("tn", APP_DIR), ("assets", APP_DIR)):
        src = os.path.join(HERE, item)
        if os.path.isfile(src):
            with open(src, "rb") as f:
                entries.append(("%s/%s" % (prefix, item), f.read(), 0o644, mtime))
        elif os.path.isdir(src):
            entries += _collect(src, "%s/%s" % (prefix, item))

    # 启动器
    launcher = ("#!/bin/sh\n"
                "exec /usr/bin/python3 /opt/zerotuner/main.py \"$@\"\n").encode()
    entries.append(("./usr/bin/%s" % PKG, launcher, 0o755, mtime))

    # APPLaunch 入口 + 图标
    with open(os.path.join(HERE, "packaging", "zerotuner.desktop"), "rb") as f:
        entries.append(("./usr/share/APPLaunch/applications/zerotuner.desktop",
                        f.read(), 0o644, mtime))
    with open(os.path.join(HERE, "assets", "icon.png"), "rb") as f:
        entries.append(("./usr/share/APPLaunch/share/images/zerotuner.png",
                        f.read(), 0o644, mtime))

    # control.tar.gz
    total = sum(len(e[1]) for e in entries)
    ctrl = CONTROL.format(pkg=PKG, version=version, arch=arch,
                          size=max(1, total // 1024)).encode()
    md5 = "".join("%s  %s\n" % (hashlib.md5(d).hexdigest(), p.lstrip("./"))
                  for p, d, _, _ in entries).encode()
    control_tar = _tar_gz([
        ("./control", ctrl, 0o644, mtime),
        ("./md5sums", md5, 0o644, mtime),
    ])

    data_tar = _tar_gz(sorted(entries, key=lambda e: e[0]))

    deb = _ar([
        ("debian-binary", b"2.0\n"),
        ("control.tar.gz", control_tar),
        ("data.tar.gz", data_tar),
    ])

    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "%s_%s_%s.deb" % (PKG, version, arch))
    with open(path, "wb") as f:
        f.write(deb)
    return path, entries


# ------------------------------------------------------------------ 校验
def verify(path):
    """不依赖 dpkg，直接从 ar 里把成员抠出来核对。"""
    with open(path, "rb") as f:
        blob = f.read()
    assert blob[:8] == b"!<arch>\n", "不是 ar 归档"
    pos, members = 8, []
    while pos + 60 <= len(blob):
        header = blob[pos:pos + 60]
        name = header[:16].decode().strip()
        size = int(header[48:58].decode().strip())
        pos += 60
        members.append((name, blob[pos:pos + size]))
        pos += size + (size % 2)
    print("  成员：%s" % ", ".join(n for n, _ in members))

    data = dict(members)
    assert data.get("debian-binary") == b"2.0\n", "debian-binary 内容不对"

    def read_tar(raw, label):
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tf:
            names = []
            for m in tf.getmembers():
                if m.isfile():
                    names.append((m.name, m.size, oct(m.mode)))
            print("  %s 共 %d 个文件" % (label, len(names)))
            return names

    ctrl = read_tar(data["control.tar.gz"], "control")
    files = read_tar(data["data.tar.gz"], "data")
    print("  control：")
    with tarfile.open(fileobj=io.BytesIO(data["control.tar.gz"]), mode="r:gz") as tf:
        for line in tf.extractfile("./control").read().decode().splitlines()[:8]:
            print("    " + line)
    for n, s, m in files[:6]:
        print("    %-52s %7d B %s" % (n, s, m))
    if len(files) > 6:
        print("    …… 其余 %d 个" % (len(files) - 6))
    return len(files)


def main():
    ap = argparse.ArgumentParser(description="打包 zerotuner 成 .deb（不需要 dpkg-deb）")
    ap.add_argument("--version", default=os.environ.get("VERSION", VERSION_DEFAULT))
    ap.add_argument("--arch", default=os.environ.get("ARCH", "arm64"))
    ap.add_argument("--out", default=os.path.join(HERE, "dist"))
    ap.add_argument("--verify", action="store_true", help="打包后解析并打印清单")
    args = ap.parse_args()

    if not os.path.exists(os.path.join(HERE, "assets", "icon.png")):
        print("[i] 先生成图标…")
        subprocess.run([sys.executable, os.path.join(HERE, "make_assets.py")], check=True)

    path, entries = build(args.version, args.arch, args.out)
    print("产出：%s（%d 个文件，%.0f KB）"
          % (path, len(entries), os.path.getsize(path) / 1024))
    if args.verify:
        print("校验：")
        verify(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
