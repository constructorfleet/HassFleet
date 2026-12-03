"""Prepare the reviewed EMQX store snapshot and controller configuration."""

import hashlib
import json
import os
import sys
from pathlib import Path

from checks import configure

REVISION = "8f6edd7051eeec606c0ae1f909a5bf3ccf1af9d1"
MANIFEST = "67bc43e2519cc7b04acc1bb3a22b013ec2561f38c8f7474076f211117bb5b9be"


def stage(root, architecture, cluster, node, network, namespace, image):
    manifest = sys.stdin.buffer.read(8193)
    if hashlib.sha256(manifest).hexdigest() != MANIFEST:
        raise ValueError("EMQX store manifest does not match the reviewed snapshot")
    configure(root, architecture, cluster, node, network, namespace)
    (root / "repo/whoami/config.yaml").unlink()
    directory = root / "repo/emqx"
    directory.mkdir()
    (directory / "config.yaml").write_bytes(manifest)
    path = root / "config.json"
    config = json.loads(path.read_text())
    config["repositories"][0].update(
        id="a0d7b954",
        url="https://github.com/hassio-addons/repository",
        name="Home Assistant Community Apps",
        revision=REVISION,
    )
    config["emqx_lab"] = True
    token_path = root / "emqx-token"
    with os.fdopen(
        os.open(token_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
    ) as token:
        token.write(os.environ["HASSFLEET_EMQX_TOKEN"])
    config["emqx_token_file"] = str(token_path)
    config["admissions"] = {"a0d7b954_emqx": {"0.10.1": image}}
    path.write_text(json.dumps(config))


if __name__ == "__main__":
    stage(Path(sys.argv[1]), *sys.argv[2:])
