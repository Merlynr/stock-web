"""Opt-in, same-origin signed Windows updates. Never follow redirects with auth."""

import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from tkinter import messagebox
from urllib import error, request

from pet_data import NoRedirect

VERSION = "2.1.0"
PUBLIC = "79e5c6528127e6c17e42e67b10a9bdec44d42c212ab38027e316c89f8f8570ec"
LIMIT = 80 * 1024 * 1024
EXE = "Xiaoman.exe"


def version(v):
    if not isinstance(v, str) or not re.fullmatch(r"\d{1,5}\.\d{1,5}\.\d{1,5}", v, re.ASCII):
        raise ValueError("版本格式无效")
    return tuple(map(int, v.split(".")))


def payload(v, digest):
    return f"Xiaoman-Windows-x64\n{v}\n{digest}\n".encode("ascii")


def verify(meta, body=None):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    v, digest = meta["version"], meta["sha256"]
    version(v)
    if not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("摘要格式无效")
    Ed25519PublicKey.from_public_bytes(bytes.fromhex(PUBLIC)).verify(
        bytes.fromhex(meta["signature"]), payload(v, digest)
    )
    if body is not None and (not body.startswith(b"MZ") or hashlib.sha256(body).hexdigest() != digest):
        raise ValueError("更新文件损坏")
    return version(v) > version(VERSION)


def download(server, auth):
    if not server.startswith("https://"):
        raise ValueError("更新需要 HTTPS")
    headers = {}
    if all(auth):
        headers = {"CF-Access-Client-Id": auth[0], "CF-Access-Client-Secret": auth[1]}

    def read(name, limit):
        req = request.Request(server + "/xiaoman-release/" + name, headers=headers)
        with request.build_opener(NoRedirect()).open(req, timeout=30) as res:
            data = res.read(limit + 1)
            if len(data) > limit:
                raise ValueError("更新文件超限")
            return data

    meta = json.loads(read("latest.json", 4096))
    if not verify(meta):
        return None
    body = read(EXE, LIMIT)
    verify(meta, body)
    return meta, body


def launch(path, *args):
    return subprocess.Popen(
        [str(path), *args], cwd=str(path.parent), env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    )


def stage(meta, body):
    if not verify(meta, body):
        raise ValueError("无新版本")
    current = Path(sys.executable)
    if not getattr(sys, "frozen", False) or current.name.lower() != EXE.lower():
        raise ValueError("仅便携版可更新")
    work = Path(tempfile.mkdtemp(prefix=".xm-update-", dir=current.parent))
    try:
        (work / "manifest").write_text(json.dumps(meta), encoding="utf8")
        (work / "candidate").write_bytes(body)
        shutil.copyfile(current, work / "installer.exe")
        launch(work / "installer.exe", "--install")
    except Exception:
        shutil.rmtree(work, ignore_errors=True)
        raise


def swap(work):
    target = work.parent / EXE
    cfg = target.with_suffix(".json")
    backup = work / "previous"
    meta = json.loads((work / "manifest").read_text(encoding="utf8"))
    candidate = work / "candidate"
    if not verify(meta, candidate.read_bytes()):
        raise ValueError("版本无效")
    if backup.exists():
        raise ValueError("更新目录已使用")
    # On Windows the one-file bootloader keeps the running EXE locked.
    for _ in range(150):
        try:
            target.rename(backup)
            break
        except PermissionError:
            time.sleep(0.2)
    else:
        raise TimeoutError("仍在运行")
    child = None
    try:
        if cfg.exists():
            shutil.copyfile(cfg, work / "settings.tmp")
            (work / "settings.tmp").rename(work / "settings")
        candidate.rename(target)
        child = launch(target, "--updated", work.name)
        for _ in range(150):
            if child.poll() is not None:
                break
            if (work / "ready").is_file():
                return True
            time.sleep(0.2)
        raise RuntimeError("新版未就绪")
    except Exception:
        if child is not None and child.poll() is None:
            # Only terminate the just-launched upgrade and its bootloader child.
            subprocess.run(
                [
                    str(Path(os.environ["SystemRoot"]) / "System32" / "taskkill.exe"),
                    "/PID",
                    str(child.pid),
                    "/T",
                    "/F",
                ],
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            child.wait(timeout=10)
        os.replace(backup, target)
        if (work / "settings").exists():
            os.replace(work / "settings", cfg)
        launch(target, "--restored", work.name)
        return False


def install():
    work = Path(sys.executable).parent
    if (
        not getattr(sys, "frozen", False)
        or not work.name.startswith(".xm-update-")
        or Path(sys.executable).name != "installer.exe"
    ):
        return
    try:
        swap(work)
    except Exception:
        messagebox.showerror("小满更新", "安装失败，请在程序目录检查旧版本和备份。")


def started(app):
    if (
        len(sys.argv) != 3
        or sys.argv[1] not in ("--updated", "--restored")
        or not re.fullmatch(r"\.xm-update-[a-z0-9_]{8}", sys.argv[2])
    ):
        return
    work = Path(sys.executable).parent / sys.argv[2]
    if not (work / "installer.exe").is_file() or work.is_junction() or work.is_symlink():
        return

    def cleanup(n=0):
        try:
            (work / "installer.exe").unlink(missing_ok=True)
            for name in ("ready", "manifest", "candidate", "previous", "settings", "settings.tmp"):
                (work / name).unlink(missing_ok=True)
            work.rmdir()
        except OSError:
            if n < 20:
                app.root.after(500, lambda: cleanup(n + 1))

    if sys.argv[1] == "--updated":
        (work / "ready").touch()
    else:
        app.updater.status = "新版启动失败，已恢复原程序与配置"
    app.root.after(2000, cleanup)


class Updater:
    def __init__(self):
        self.status = "尚未检查"
        self.busy = False
        self.results = queue.Queue()
        self.next = time.monotonic() + 60

    def check(self, app, automatic=False):
        if self.busy:
            return
        self.busy = True
        self.next = time.monotonic() + 86400
        self.status = "正在检查签名版本…"
        server = app.cfg["server"]
        auth = list(app.store.auth)
        gen = app.generation

        def run():
            try:
                result = download(server, auth)
            except error.HTTPError as e:
                result = "服务端尚未发布版本" if e.code == 404 else f"更新服务 HTTP {e.code}"
            except Exception:
                result = "未能验证更新，请检查网络、HTTPS 地址或发布签名。"
            self.results.put((gen, automatic, result))

        threading.Thread(target=run, daemon=True).start()

    def poll(self, app, now):
        if app.cfg["updates"] and now >= self.next:
            self.check(app, True)
        if self.results.empty() or app.silent() and not app.options:
            return
        gen, automatic, result = self.results.get_nowait()
        self.busy = False
        if gen != app.generation or automatic and not app.cfg["updates"]:
            self.status = "检查已取消"
            return
        if isinstance(result, str) or not result:
            self.status = result or "当前已是最新版本"
            return
        meta, body = result
        self.status = f"已验证新版 {meta['version']}"
        if messagebox.askyesno(
            "小满更新", self.status + "，立即安装并重启小满？", parent=app.options or app.root
        ):
            try:
                app.store.save()
                stage(meta, body)
            except Exception:
                self.status = "无法安装，请使用可写目录内的 Xiaoman.exe"
                return
            app.exit()
