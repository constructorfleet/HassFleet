"""Shared identifiers and disposable guest network restrictions."""

import re
from ipaddress import IPv4Address, IPv4Network, IPv6Address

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


def link_local_address(value):
    """Use an unscoped link-local literal with a separately selected interface."""
    address = IPv6Address(value)
    if not address.is_link_local or address.scope_id is not None:
        raise ValueError("IPv6 fixture address must be an unscoped link-local host")
    return str(address)


def uri_host(address):
    """Bracket IPv6 literals in HTTP authorities."""
    return f"[{address}]" if ":" in address else address


def run_id(value):
    """Keep each advertisement and its descriptor attributable to one run."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", value):
        raise ValueError("run ID must be 1-32 lowercase letters, digits, or hyphens")
    return value
