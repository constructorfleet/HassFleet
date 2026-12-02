"""Shared identifiers and disposable guest network restrictions."""

import re
from ipaddress import IPv4Address, IPv4Network

GUEST_NETWORK = IPv4Network("10.0.14.0/24")
MDNS_SERVICE = "_esphomelib._tcp.local."
SSDP_TARGET = "upnp:rootdevice"


def guest_address(value):
    """Accept only unicast host addresses in the authorized guest subnet."""
    address = IPv4Address(value)
    if address not in GUEST_NETWORK or address in (
        GUEST_NETWORK.network_address,
        GUEST_NETWORK.broadcast_address,
    ):
        raise ValueError(f"address must be a host on {GUEST_NETWORK}")
    return str(address)


def run_id(value):
    """Keep each advertisement and its descriptor attributable to one run."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", value):
        raise ValueError("run ID must be 1-32 lowercase letters, digits, or hyphens")
    return value
