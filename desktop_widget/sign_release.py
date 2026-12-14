"""Developer-only. Run after building the reviewed clean Windows release."""

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pet_data import protect
from updater import EXE, VERSION, payload, verify


def main():
    exe = Path(sys.argv[1])
    dest = Path(sys.argv[2]) / "xiaoman-release"
    secret = os.environ.get("XIAOMAN_SIGNING_KEY")
    if secret:
        key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(secret.strip()))
    else:
        vault = Path(os.environ["LOCALAPPDATA"]) / "XiaomanPublisher" / "signing.dpapi"
        key = Ed25519PrivateKey.from_private_bytes(protect(vault.read_bytes(), True))
    body = exe.read_bytes()
    digest = hashlib.sha256(body).hexdigest()
    sig = key.sign(payload(VERSION, digest)).hex()
    meta = dict(version=VERSION, sha256=digest, signature=sig)
    verify(meta, body)
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(exe, dest / EXE)
    (dest / "latest.json").write_text(json.dumps(meta), encoding="utf8")


if __name__ == "__main__":
    main()
