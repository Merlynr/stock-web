"""Run once as the original Windows publisher to configure the repository signing secret."""
import os
import subprocess
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pet_data import protect
from updater import PUBLIC


def main():
    vault = Path(os.environ['LOCALAPPDATA']) / 'XiaomanPublisher' / 'signing.dpapi'
    raw = protect(vault.read_bytes(), True)
    key = Ed25519PrivateKey.from_private_bytes(raw)
    if key.public_key().public_bytes_raw().hex() != PUBLIC:
        raise SystemExit('发布私钥与客户端公钥不匹配')
    subprocess.run(['gh', 'secret', 'set', 'XIAOMAN_SIGNING_KEY', '--repo', 'Merlynr/stock-web'],
                   input=raw.hex(), text=True, check=True)
    print('已配置发布签名 Secret')


if __name__ == '__main__':
    main()
