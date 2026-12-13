"""Build with Python 3.13 x64, Pillow 13 and PyInstaller 6.22."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from pet_data import DEFAULT
from xiaoman import draw_pet

root = Path(__file__).resolve().parent
dist = root / "dist"
dist.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory() as tmp:
    icon = Path(tmp) / "pet.ico"
    draw_pet("idle", 0).crop((30, 0, 228, 198)).save(icon)
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--onefile",
            "--windowed",
            "--hidden-import=pystray._win32",
            "--noconfirm",
            "--clean",
            "--name",
            "Xiaoman",
            "--icon",
            str(icon),
            "--distpath",
            str(dist),
            "--workpath",
            tmp,
            "--specpath",
            tmp,
            "--log-level",
            "WARN",
            str(root / "client.py"),
        ],
        cwd=root,
        check=True,
    )
cfg = dist / "Xiaoman.json"
if not cfg.exists():
    cfg.write_text(json.dumps(DEFAULT, indent=2), encoding="utf8")
