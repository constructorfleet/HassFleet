"""Publish synthetic mDNS and SSDP records on one disposable guest interface."""

import argparse
import json
import signal
import socket
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address
from threading import Event, Thread
from uuid import NAMESPACE_URL, uuid5

from lan import (
    GUEST_NETWORK,
    MDNS_SERVICE,
    SSDP_TARGET,
    guest_address,
    link_local_address,
    run_id,
    uri_host,
)

SSDP_MULTICAST = ("239.255.255.250", 1900)
SSDP_MULTICAST_V6 = "ff02::c"


def identities(run, listen, description_port):
    name = f"hassfleet-{run}"
    return (
        name,
        f"uuid:{uuid5(NAMESPACE_URL, f'hassfleet-lab:{listen}:{run}')}",
        f"http://{uri_host(listen)}:{description_port}/{run}.xml",
    )


def description(name, udn):
    return f"""<?xml version="1.0"?>
<root xmlns="urn:schemas-upnp-org:device-1-0">
  <specVersion><major>1</major><minor>0</minor></specVersion>
  <device>
    <deviceType>urn:hassfleet-lab:device:DiscoveryFixture:1</deviceType>
    <friendlyName>{name}</friendlyName>
    <manufacturer>HassFleet Lab</manufacturer>
    <modelName>Disposable discovery fixture</modelName>
    <UDN>{udn}</UDN>
  </device>
</root>
""".encode()


def ssdp_announcement(host, udn, location, alive=True):
    headers = [
        "NOTIFY * HTTP/1.1",
        f"HOST: {host}",
        f"NT: {SSDP_TARGET}",
        f"NTS: {'ssdp:alive' if alive else 'ssdp:byebye'}",
        f"USN: {udn}::{SSDP_TARGET}",
    ]
    if alive:
        headers.extend(
            (
                "CACHE-CONTROL: max-age=30",
                f"LOCATION: {location}",
                "SERVER: Linux UPnP/1.0 HassFleet-Lab/0.1",
            )
        )
    return ("\r\n".join(headers) + "\r\n\r\n").encode()


class LinkLocalServer(ThreadingHTTPServer):
    address_family = socket.AF_INET6


@contextmanager
def description_server(address, path, content):
    server_type = LinkLocalServer if len(address) == 4 else ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            client = ip_address(self.client_address[0])
            allowed = (
                client.is_link_local if client.version == 6 else client in GUEST_NETWORK
            )
            if not allowed:
                self.send_error(403)
                return
            if self.path != path:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/xml")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

    with server_type(address, Handler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield
        finally:
            server.shutdown()
            thread.join()


def serve(listen, port, run, duration, interface=None):
    from zeroconf import IPVersion, ServiceInfo, Zeroconf

    name, udn, location = identities(run, listen, port)
    scope = socket.if_nametoindex(interface) if interface else None
    if scope is None:
        family = socket.AF_INET
        descriptor_address = (listen, port)
        ssdp_target = SSDP_MULTICAST
        zeroconf_version = IPVersion.V4Only
        zeroconf_interface = listen
    else:
        family = socket.AF_INET6
        descriptor_address = (listen, port, 0, scope)
        ssdp_target = (SSDP_MULTICAST_V6, SSDP_MULTICAST[1], 0, scope)
        zeroconf_version = IPVersion.V6Only
        zeroconf_interface = scope
    ssdp_host = f"{uri_host(ssdp_target[0])}:{ssdp_target[1]}"
    # Deliberately do not provide a real ESPHome API on the advertised port.
    service = ServiceInfo(
        MDNS_SERVICE,
        f"{name}.{MDNS_SERVICE}",
        addresses=[ip_address(listen).packed],
        interface_index=scope,
        port=6053,
        properties={"friendly_name": name, "lab": run},
        server=f"{name}.local.",
    )
    stopped = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stopped.set())
    with (
        socket.socket(family, socket.SOCK_DGRAM) as udp,
        description_server(descriptor_address, f"/{run}.xml", description(name, udn)),
        Zeroconf(
            interfaces=[zeroconf_interface], ip_version=zeroconf_version
        ) as zeroconf,
    ):
        if scope is None:
            udp.setsockopt(
                socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(listen)
            )
            udp.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
        else:
            udp.bind((listen, 0, 0, scope))
            udp.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_MULTICAST_IF, scope)
            udp.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_MULTICAST_HOPS, 1)
        zeroconf.register_service(service)
        try:
            print(
                json.dumps({"run": run, "mdns": service.name, "ssdp": location}),
                flush=True,
            )
            deadline = time.monotonic() + duration
            while (
                not stopped.is_set() and (remaining := deadline - time.monotonic()) > 0
            ):
                udp.sendto(ssdp_announcement(ssdp_host, udn, location), ssdp_target)
                stopped.wait(min(5, remaining))
        finally:
            udp.sendto(
                ssdp_announcement(ssdp_host, udn, location, alive=False), ssdp_target
            )
            zeroconf.unregister_service(service)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--listen", required=True)
    parser.add_argument("--interface", help="required for a link-local IPv6 address")
    parser.add_argument("--port", type=int, default=18080)
    parser.add_argument("--run-id", required=True, type=run_id)
    parser.add_argument("--duration", type=int, default=150)
    args = parser.parse_args()
    if args.duration < 1:
        parser.error("duration must be positive")
    if args.interface and args.duration > 600:
        parser.error("IPv6 fixture duration must not exceed 600 seconds")
    try:
        listen = (
            link_local_address(args.listen)
            if args.interface
            else guest_address(args.listen)
        )
    except ValueError as error:
        parser.error(str(error))
    serve(listen, args.port, args.run_id, args.duration, args.interface)


if __name__ == "__main__":
    main()
