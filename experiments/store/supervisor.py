"""Probe of the stock Core-to-Supervisor catalog contract."""

import json
import os
from hmac import compare_digest
from pathlib import Path

import yaml
from aiohttp import web

manifest = yaml.safe_load(
    Path(__file__).with_name("fixtures").joinpath("mosquitto.yaml").read_text()
)
authorization = f"Bearer {os.environ['SUPERVISOR_TOKEN']}".encode()
probe_ip = "127.0.0.1"
arch = "aarch64"
version = "0.0.0"
core_version = "2026.11.3"
store = {
    "addons": [
        {
            "advanced": False,
            "arch": manifest["arch"],
            "available": arch in manifest["arch"],
            "build": False,
            "description": manifest["description"],
            "documentation": False,
            "homeassistant": None,
            "icon": False,
            "installed": False,
            "logo": False,
            "name": manifest["name"],
            "repository": "core",
            "slug": f"core_{manifest['slug']}",
            "stage": "stable",
            "update_available": False,
            "url": manifest["url"],
            "version_latest": manifest["version"],
            "version": None,
        },
    ],
    "repositories": [
        {
            "slug": "core",
            "name": "Official apps",
            "source": "core",
            "url": "https://github.com/home-assistant/apps",
            "maintainer": "Home Assistant",
        },
    ],
}
reads = {
    "/supervisor/ping": True,
    "/info": {
        "arch": arch,
        "channel": "stable",
        "docker": "29.9.3",
        "features": [],
        "hassos": None,
        "homeassistant": core_version,
        "hostname": None,
        "logging": "info",
        "machine": None,
        "machine_id": None,
        "operating_system": None,
        "state": "running",
        "supervisor": version,
        "supported": False,
        "supported_arch": [arch],
        "timezone": "UTC",
    },
    "/core/info": {
        "arch": arch,
        "audio_input": None,
        "audio_output": None,
        "backups_exclude_database": False,
        "boot": False,
        "duplicate_log_file": False,
        "image": "ghcr.io/home-assistant/home-assistant",
        "ip_address": probe_ip,
        "machine": None,
        "port": 80,
        "ssl": False,
        "update_available": False,
        "version": core_version,
        "version_latest": None,
        "watchdog": False,
    },
    "/supervisor/info": {
        "arch": arch,
        "auto_update": False,
        "channel": "stable",
        "country": None,
        "debug": False,
        "debug_block": False,
        "detect_blocking_io": False,
        "diagnostics": False,
        "feature_flags": {},
        "healthy": False,
        "ip_address": probe_ip,
        "logging": "info",
        "supported": False,
        "timezone": "UTC",
        "update_available": False,
        "version": version,
        "version_latest": None,
    },
    "/os/info": {
        "board": None,
        "boot": None,
        "boot_slots": {},
        "data_disk": None,
        "update_available": False,
        "version": None,
        "version_latest": None,
        "version_pending": None,
    },
    "/host/info": {
        "agent_version": None,
        "apparmor_version": None,
        "boot_timestamp": None,
        "broadcast_llmnr": None,
        "broadcast_mdns": None,
        "chassis": None,
        "cpe": None,
        "deployment": None,
        "disk_free": 0,
        "disk_life_time": None,
        "disk_total": 0,
        "disk_used": 0,
        "dt_synchronized": None,
        "dt_utc": None,
        "features": [],
        "hostname": None,
        "kernel": None,
        "llmnr_hostname": None,
        "operating_system": None,
        "startup_time": None,
        "timezone": None,
        "use_ntp": None,
        "virtualization": None,
    },
    "/store": store,
    "/addons": {"addons": []},
    "/network/info": {
        "docker": {
            "address": "127.0.0.0/8",
            "dns": probe_ip,
            "gateway": probe_ip,
            "interface": "fixture",
        },
        "interfaces": [],
        "host_internet": None,
        "supervisor_internet": False,
    },
    "/ingress/panels": {"panels": {}},
    "/mounts": {"default_backup_mount": None, "mounts": []},
    "/jobs/info": {"ignore_conditions": [], "jobs": []},
    "/discovery": {"discovery": []},
    "/resolution/info": {
        "checks": [],
        "issues": [],
        "suggestions": [],
        "unhealthy": [],
        "unsupported": [],
    },
    "/available_updates": {"available_updates": []},
}


async def handle(request):
    if not compare_digest(
        request.headers.get("Authorization", "").encode(),
        authorization,
    ):
        status = 401
        payload = {"result": "error", "message": "The probe requires a bearer token"}
    elif request.method == "GET" and request.path in reads:
        status = 200
        payload = {"result": "ok", "data": reads[request.path]}
    elif request.method == "POST" and request.path == "/supervisor/update":
        status = 400
        payload = {"result": "error", "message": "The probe has no software updater"}
    elif request.method == "POST" and request.path == "/supervisor/options":
        try:
            options = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            options = None
        if (
            isinstance(options, dict)
            and set(options) == {"diagnostics"}
            and options["diagnostics"] is False
        ):
            status = 200
            payload = {"result": "ok", "data": {}}
        else:
            status = 501
            payload = {
                "result": "error",
                "message": "Only diagnostics=false is supported",
            }
    else:
        status = 501
        payload = {"result": "error", "message": "Outside the read-only catalog probe"}
    print(
        request.method,
        request.path,
        status,
        "source=" + request.headers.get("X-Hass-Source", "-"),
        flush=True,
    )
    return web.json_response(payload, status=status)


app = web.Application()
app.router.add_route("*", "/{tail:.*}", handle)
if __name__ == "__main__":
    web.run_app(app, host="0.0.0.0", port=8080, access_log=None)
