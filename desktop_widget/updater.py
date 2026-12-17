"""Signed Windows updates. GitHub releases and authenticated self-hosting use separate transports."""

import hashlib
import json
import os
import queue
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from tkinter import messagebox
from urllib import error, parse, request

from pet_data import NoRedirect, data_path

VERSION = "2.2.17"
RELEASES = "https://github.com/Merlynr/stock-web/releases"
ASSET_HOSTS = {"github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}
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


class UpdateError(ValueError):
    """Only display messages authored here, never raw response data or signed URLs."""


class AssetRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        dest = parse.urlsplit(newurl)
        if dest.scheme != "https" or dest.netloc.lower() not in ASSET_HOSTS:
            raise UpdateError("更新链接跳转到了不受信任的地址，已停止。")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def read_asset(opener, url, limit, headers):
    req = request.Request(url, headers={"User-Agent": "Xiaoman/" + VERSION, **headers})
    with opener.open(req, timeout=30) as res:
        if res.headers.get_content_type() == "text/html":
            raise UpdateError("更新地址返回了网页，请检查登录或下载权限。")
        data = res.read(limit + 1)
        if len(data) > limit:
            raise UpdateError("更新文件超过大小限制。")
        return data


def discover(include_preview=False):
    """Discover releases without sending service credentials or executing release content."""
    raw = read_asset(
        request.build_opener(NoRedirect()),
        "https://api.github.com/repos/Merlynr/stock-web/releases?per_page=100",
        2 * 1024 * 1024,
        {"Accept": "application/vnd.github+json"},
    )
    rows = json.loads(raw)
    if not isinstance(rows, list):
        raise UpdateError("发行列表格式无效。")
    releases = []
    for row in rows:
        if not isinstance(row, dict) or row.get("draft"):
            continue
        tag = row.get("tag_name", "")
        try:
            v = tag.removeprefix("v")
            order = version(v)
        except (ValueError, AttributeError):
            continue
        if tag != "v" + v:
            continue
        names = {a.get("name") for a in row.get("assets", []) if isinstance(a, dict)}
        releases.append(
            dict(
                version=v,
                order=order,
                preview=bool(row.get("prerelease")),
                notes=str(row.get("body") or "暂无更新日志")[:20000],
                url=RELEASES + "/tag/" + tag,
                signed={"latest.json", EXE} <= names,
            )
        )
    candidates = [r for r in releases if include_preview or not r["preview"]]
    chosen = max(candidates, key=lambda r: r["order"], default=None)
    preview = max(
        (r for r in releases if r["preview"] and r["order"] > version(VERSION)),
        key=lambda r: r["order"],
        default=None,
    )
    return dict(release=chosen, preview=preview)


def github_check(include_preview=False):
    info = discover(include_preview)
    chosen = info["release"]
    info["package"] = None
    if chosen and chosen["order"] > version(VERSION) and chosen["signed"]:
        info["package"] = download(release_version=chosen["version"])
    return info


def download(server=None, auth=None, release_version=None):
    from cryptography.exceptions import InvalidSignature

    headers = {}
    if server is None:
        opener = request.build_opener(AssetRedirect())
        base = RELEASES + (
            "/download/v" + release_version + "/" if release_version else "/latest/download/"
        )
    else:
        if not server.startswith("https://"):
            raise UpdateError("自建更新服务需要 HTTPS。")
        opener = request.build_opener(NoRedirect())
        base = server + "/xiaoman-release/"
        if auth and all(auth):
            headers = {"CF-Access-Client-Id": auth[0], "CF-Access-Client-Secret": auth[1]}

    manifest = read_asset(opener, base + "latest.json", 4096, headers)
    try:
        meta = json.loads(manifest)
        newer = verify(meta)
        if release_version and meta["version"] != release_version:
            raise UpdateError("更新清单版本与发行版不一致。")
    except InvalidSignature as exc:
        raise UpdateError("更新清单签名无效，已停止下载。") from exc
    except (KeyError, TypeError, ValueError) as exc:
        raise UpdateError("更新清单格式无效，请检查 latest.json。") from exc
    if not newer:
        return None
    if server is None:
        # Pin the binary to the signed version even if a new release appears mid-check.
        base = RELEASES + "/download/v" + meta["version"] + "/"
    body = read_asset(opener, base + EXE, LIMIT, headers)
    try:
        verify(meta, body)
    except (InvalidSignature, ValueError) as exc:
        raise UpdateError("安装包与签名清单不符，已停止安装。") from exc
    return meta, body


def failure(exc):
    if isinstance(exc, UpdateError):
        return str(exc)
    if isinstance(exc, error.HTTPError):
        hint = {
            401: "需要授权",
            403: "访问被拒，请检查更新源的访问权限",
            404: "未找到发布文件",
            429: "请求过于频繁，请稍后重试",
        }.get(exc.code, "请稍后重试")
        if 300 <= exc.code < 400:
            hint = "更新请求被重定向，请检查登录和地址"
        return f"HTTP {exc.code} · {hint}"
    cause = getattr(exc, "reason", exc)
    if isinstance(cause, ssl.SSLError):
        return "HTTPS 验证失败，请检查证书和系统时间。"
    if isinstance(cause, TimeoutError):
        return "下载超时，请稍后重试。"
    if isinstance(cause, socket.gaierror):
        return "域名解析失败，请检查 DNS。"
    return "更新请求失败，请检查网络和代理。"


def launch(path, *args):
    return subprocess.Popen(
        [str(path), *args], cwd=str(path.parent), env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    )


def stage(meta, body, config=None):
    if not verify(meta, body):
        raise ValueError("无新版本")
    current = Path(sys.executable)
    if not getattr(sys, "frozen", False) or current.name.lower() != EXE.lower():
        raise ValueError("仅便携版可更新")
    work = Path(tempfile.mkdtemp(prefix=".xm-update-", dir=current.parent))
    try:
        data = Path(config or data_path()).resolve()
        (work / "context").write_text(json.dumps({"config": str(data)}), encoding="utf8")
        (work / "manifest").write_text(json.dumps(meta), encoding="utf8")
        (work / "candidate").write_bytes(body)
        shutil.copyfile(current, work / "installer.exe")
        launch(work / "installer.exe", "--install")
    except Exception:
        shutil.rmtree(work, ignore_errors=True)
        raise


def swap(work):
    target = work.parent / EXE
    context = work / "context"
    cfg = (
        Path(json.loads(context.read_text(encoding="utf8"))["config"])
        if context.exists()
        else target.with_suffix(".json")
    )
    cfg_backup = cfg.with_suffix(".json.bak")
    backup = work / "previous"
    meta = json.loads((work / "manifest").read_text(encoding="utf8"))
    candidate = work / "candidate"
    if not verify(meta, candidate.read_bytes()):
        raise ValueError("版本无效")
    if backup.exists():
        raise ValueError("更新目录已使用")
    # Finish all snapshots before changing the executable, so failed backup writes
    # cannot remove or overwrite an original configuration.
    if cfg.exists():
        shutil.copyfile(cfg, work / "settings.tmp")
        (work / "settings.tmp").replace(work / "settings")
    if cfg_backup.exists():
        shutil.copyfile(cfg_backup, work / "settings.bak")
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
        else:
            cfg.unlink(missing_ok=True)
        if (work / "settings.bak").exists():
            os.replace(work / "settings.bak", cfg_backup)
        else:
            cfg_backup.unlink(missing_ok=True)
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
            for name in (
                "ready",
                "manifest",
                "candidate",
                "previous",
                "settings",
                "settings.tmp",
                "settings.bak",
                "context",
            ):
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
        self.notes = "检查后显示更新日志"
        self.release_url = RELEASES
        self.results = queue.Queue()
        self.next = time.monotonic() + 60
        self.pending = None
        self.retry = 0

    def check(self, app, automatic=False):
        if self.busy:
            return
        if self.pending:
            self.try_install(app, automatic)
            return
        self.busy = True
        self.next = time.monotonic() + 86400
        custom = app.cfg["server_updates"]
        source = "自建服务" if custom else "GitHub"
        self.status = f"正在检查 {source} 签名版本…"
        args = (app.cfg["server"], list(app.store.auth)) if custom else ()
        gen = app.generation
        # Unattended installation is always restricted to the stable channel.
        preview = app.cfg.get("preview_updates", False) and not (
            automatic and app.cfg.get("auto_install", False)
        )

        def run():
            try:
                result = download(*args) if custom else github_check(preview)
            except Exception as exc:
                result = failure(exc)
            self.results.put((gen, automatic, custom, preview, result))

        threading.Thread(target=run, daemon=True).start()

    def poll(self, app, now):
        if self.pending:
            self.try_install(app, automatic=True)
            if getattr(app, "closing", False):
                return
        if app.cfg["updates"] and now >= self.next:
            self.check(app, True)
        if self.results.empty():
            return
        gen, automatic, custom, preview, result = self.results.get_nowait()
        self.busy = False
        if (
            custom != app.cfg["server_updates"]
            or (
                not custom
                and preview
                != (
                    app.cfg.get("preview_updates", False)
                    and not (automatic and app.cfg.get("auto_install", False))
                )
            )
            or (custom and gen != app.generation)
            or (automatic and not app.cfg["updates"])
        ):
            self.status = "检查已取消"
            return
        preview_package = False
        if not isinstance(result, str):
            self.retry = 0
        if isinstance(result, dict):
            chosen, available = result["release"], result["preview"]
            self.notes = chosen["notes"] if chosen else "暂无正式发行版"
            self.release_url = chosen["url"] if chosen else RELEASES
            self.status = "GitHub · 暂无可用发行版"
            if chosen:
                kind = "测试版" if chosen["preview"] else "正式版"
                newer = chosen["order"] > version(VERSION)
                self.status = f"最新{kind} {chosen['version']} · " + (
                    "发现新版本" if newer else "当前版本已是最新或更新"
                )
                if newer and not chosen["signed"]:
                    self.status += " · 请打开发行页手动下载"
            if available and (not chosen or available["order"] > chosen["order"]):
                self.status += f"；另有测试版 {available['version']} 可手动下载"
                self.release_url = available["url"]
                self.notes += "\n\n测试版 " + available["version"] + "\n" + available["notes"]
            if not result["package"]:
                return
            preview_package = bool(chosen and chosen["preview"])
            result = result["package"]
        if isinstance(result, str) or not result:
            source = "自建服务" if custom else "GitHub"
            self.status = source + " · " + (result or "当前已是最新版本")
            if isinstance(result, str):
                self.retry += 1
                delay = min(3600, 60 * 2 ** min(self.retry, 6))
                self.next = now + delay
                self.status += f" · {delay // 60} 分钟后重试"
            return
        meta, body = result
        self.pending = (meta, body, custom, preview_package)
        self.status = f"已验证新版 {meta['version']}"
        self.try_install(app, automatic)

    def try_install(self, app, automatic=True):
        if not self.pending:
            return
        meta, body, custom, preview = self.pending
        if custom != app.cfg["server_updates"] or (preview and not app.cfg.get("preview_updates")):
            self.pending = None
            self.status = "更新源或通道已改变，请重新检查"
            return
        unattended = app.cfg.get("auto_install", False) and not preview
        if automatic and not unattended:
            self.status = f"新版 {meta['version']} 已下载验签，点击检查更新安装"
            return
        editing = any(getattr(app, k, None) for k in ("settings", "options", "studio", "detail", "journal"))
        risks = bool(app.store.pending()) if hasattr(app.store, "pending") else False
        if (
            app.silent()
            or getattr(app, "pressed", False)
            or risks
            or (unattended and automatic and editing)
        ):
            self.status = f"新版 {meta['version']} 已就绪，等待结束免打扰、操作窗口或待确认提醒"
            return
        if not unattended and not messagebox.askyesno(
            "小满更新",
            f"已验证新版 {meta['version']}，立即安装并重启小满？",
            parent=app.options or app.root,
        ):
            self.status = f"已暂缓新版 {meta['version']}，点击检查更新可重新安装"
            return
        try:
            # Preserve the exact Store path and save once before starting the installer.
            app.store.save()
            stage(meta, body, app.store.path)
        except Exception:
            self.pending = None
            self.next = time.monotonic() + 3600
            self.status = "无法安装，请检查程序目录和数据目录写入权限，一小时后重试"
            return
        self.pending = None
        app.exit()
