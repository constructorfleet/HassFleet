"""Enable ingress only for three distinct private lab addresses."""

import json
import sys
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path

PRIVATE = tuple(
    IPv4Network(prefix) for prefix in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)
PORT = 19083


def ingress_config(baseline, *, controller_ip, core_ip, manager_ip):
    addresses = tuple(map(IPv4Address, (controller_ip, core_ip, manager_ip)))
    if len(set(addresses)) != 3 or any(
        not any(address in subnet for subnet in PRIVATE) for address in addresses
    ):
        raise ValueError("Expected distinct RFC1918 ingress lab addresses")
    if baseline.get("emqx_lab") is not True or "emqx_ingress" in baseline:
        raise ValueError("Expected a fresh EMQX lab configuration")
    return {
        **baseline,
        "listen": {**baseline["listen"], "host": str(addresses[0])},
        "emqx_ingress": {
            "backend_url": f"http://{addresses[2]}:{PORT}",
            "core_socket": "/run/core/supervisor.sock",
            "core_peer": str(addresses[1]),
        },
    }


if __name__ == "__main__":
    path, controller, core, manager = sys.argv[1:]
    config_file = Path(path)
    config = json.loads(config_file.read_text())
    config_file.write_text(
        json.dumps(
            ingress_config(
                config, controller_ip=controller, core_ip=core, manager_ip=manager
            )
        )
    )
