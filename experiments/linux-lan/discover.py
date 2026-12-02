"""Read stock Core's admin discovery streams and match this lab's fixtures."""

import argparse
import json
import os
import sys
import time
from ipaddress import ip_address
from urllib.parse import urlsplit

from lan import (
    MDNS_SERVICE,
    SSDP_TARGET,
    guest_address,
    link_local_address,
    run_id,
    uri_host,
)

SUBSCRIPTIONS = {1: "zeroconf/subscribe_discovery", 2: "ssdp/subscribe_discovery"}


class DiscoveryEvidence:
    """Retain records only for the expected run, guest, and protocol."""

    def __init__(self, run, guest, descriptor_port):
        name = f"hassfleet-{run}"
        self.mdns_name = f"{name}.{MDNS_SERVICE}"
        self.ssdp_name = name
        self.guest = ip_address(guest)
        self.descriptor_port = descriptor_port
        self.descriptor_path = f"/{run}.xml"
        self.ssdp_location = (
            f"http://{uri_host(guest)}:{descriptor_port}{self.descriptor_path}"
        )
        self.results = {}

    @property
    def complete(self):
        return "mdns" in self.results and "ssdp" in self.results

    def matches_address(self, address):
        if not isinstance(address, str):
            return False
        try:
            return ip_address(address.partition("%")[0]) == self.guest
        except ValueError:
            return False

    def matches_location(self, location):
        if self.guest.version == 4:
            return location == self.ssdp_location
        if not isinstance(location, str):
            return False
        try:
            url = urlsplit(location)
            return (
                url.scheme == "http"
                and url.username is None
                and url.path == self.descriptor_path
                and url.port == self.descriptor_port
                and not url.query
                and not url.fragment
                and self.matches_address(url.hostname)
            )
        except ValueError:
            return False

    def observe(self, message):
        if message.get("type") != "event":
            return
        subscription = message.get("id")
        for entry in message.get("event", {}).get("add", []):
            if (
                subscription == 1
                and entry.get("name") == self.mdns_name
                and entry.get("type") == MDNS_SERVICE
                and any(
                    self.matches_address(address)
                    for address in entry.get("ip_addresses", [])
                )
            ):
                self.results["mdns"] = {
                    "name": self.mdns_name,
                    "type": MDNS_SERVICE,
                    "ip_addresses": entry["ip_addresses"],
                }
            if (
                subscription == 2
                and self.matches_location(entry.get("ssdp_location"))
                and entry.get("ssdp_st") == SSDP_TARGET
            ):
                details = {"location": entry["ssdp_location"], "st": SSDP_TARGET}
                if entry.get("name") == self.ssdp_name:
                    self.results.pop("ssdp_notice", None)
                    self.results["ssdp"] = {"name": self.ssdp_name, **details}
                elif self.guest.version == 6 and "ssdp" not in self.results:
                    self.results["ssdp_notice"] = details


def discover(core, token, timeout, evidence):
    """Wait for successful subscriptions and both fixture observations."""
    from websockets.sync.client import connect

    deadline = time.monotonic() + timeout
    with connect(core, open_timeout=min(10, timeout), proxy=None) as connection:
        greeting = json.loads(
            connection.recv(timeout=max(0, deadline - time.monotonic()))
        )
        if greeting.get("type") != "auth_required":
            raise ValueError("Core did not request authentication")
        connection.send(json.dumps({"type": "auth", "access_token": token}))
        result = json.loads(
            connection.recv(timeout=max(0, deadline - time.monotonic()))
        )
        if result.get("type") != "auth_ok":
            raise ValueError("Core rejected the lab administrator credential")
        for identifier, command in SUBSCRIPTIONS.items():
            connection.send(json.dumps({"type": command, "id": identifier}))

        acknowledged = set()
        while not evidence.complete or len(acknowledged) != len(SUBSCRIPTIONS):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("timed out waiting for stock Core discovery")
            message = json.loads(connection.recv(timeout=remaining))
            identifier = message.get("id")
            if message.get("type") == "result" and identifier in SUBSCRIPTIONS:
                if not message.get("success"):
                    raise ValueError(f"Core rejected {SUBSCRIPTIONS[identifier]}")
                acknowledged.add(identifier)
            evidence.observe(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", required=True, type=guest_address)
    parser.add_argument("--core-port", type=int, default=8123)
    fixtures = parser.add_mutually_exclusive_group(required=True)
    fixtures.add_argument("--fixture", type=guest_address)
    fixtures.add_argument("--fixture-ipv6", type=link_local_address)
    parser.add_argument("--descriptor-port", type=int, default=18080)
    parser.add_argument("--run-id", required=True, type=run_id)
    parser.add_argument("--timeout", type=int, default=75)
    args = parser.parse_args()
    if args.fixture == args.core:
        parser.error("Core and fixture must be on distinct guests")
    if args.timeout < 1:
        parser.error("timeout must be positive")
    token = os.environ.get("HASSFLEET_LAB_HA_TOKEN")
    if not token:
        parser.error("HASSFLEET_LAB_HA_TOKEN must contain the disposable Core token")

    evidence = DiscoveryEvidence(
        args.run_id, args.fixture or args.fixture_ipv6, args.descriptor_port
    )
    url = f"ws://{args.core}:{args.core_port}/api/websocket"
    status = 0
    try:
        discover(url, token, args.timeout, evidence)
    except (OSError, ValueError) as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        status = 1
    print(json.dumps({"run": args.run_id, "core": args.core, **evidence.results}))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
