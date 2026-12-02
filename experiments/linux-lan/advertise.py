"""Publish synthetic mDNS and SSDP records on one disposable guest interface."""

import argparse
import json
import signal
import socket
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address
from threading import Event, Thread
from uuid import NAMESPACE_URL, uuid5

from lan import GUEST_NETWORK, MDNS_SERVICE, SSDP_TARGET, guest_address, run_id

SSDP_MULTICAST = ("239.255.255.250", 1900)


def identities(run, listen, description_port):
    name = f"hassfleet-{run}"
    return (
        name,
        f"uuid:{uuid5(NAMESPACE_URL, f'hassfleet-lab:{listen}:{run}')}",
        f"http://{listen}:{description_port}/{run}.xml",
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


def announce(sock, udn, location, alive=True):
    headers = [
        "NOTIFY * HTTP/1.1",
        f"HOST: {SSDP_MULTICAST[0]}:{SSDP_MULTICAST[1]}",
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
    sock.sendto(("\r\n".join(headers) + "\r\n\r\n").encode(), SSDP_MULTICAST)


@contextmanager
def description_server(listen, port, path, content):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if ip_address(self.client_address[0]) not in GUEST_NETWORK:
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

    with ThreadingHTTPServer((listen, port), Handler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield
        finally:
            server.shutdown()
            thread.join()


def serve(listen, port, run, duration):
    from zeroconf import IPVersion, ServiceInfo, Zeroconf

    name, udn, location = identities(run, listen, port)
    # Deliberately do not provide a real ESPHome API on the advertised port.
    service = ServiceInfo(
        MDNS_SERVICE,
        f"{name}.{MDNS_SERVICE}",
        addresses=[socket.inet_aton(listen)],
        port=6053,
        properties={"friendly_name": name, "lab": run},
        server=f"{name}.local.",
    )
    stopped = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stopped.set())
    with (
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp,
        description_server(listen, port, f"/{run}.xml", description(name, udn)),
        Zeroconf(interfaces=[listen], ip_version=IPVersion.V4Only) as zeroconf,
    ):
        udp.setsockopt(
            socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(listen)
        )
        udp.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
        zeroconf.register_service(service)
        try:
            print(
                json.dumps({"run": run, "mdns": service.name, "ssdp": location}),
                flush=True,
            )
            import time

            deadline = time.monotonic() + duration
            while (
                not stopped.is_set() and (remaining := deadline - time.monotonic()) > 0
            ):
                announce(udp, udn, location)
                stopped.wait(min(5, remaining))
        finally:
            announce(udp, udn, location, alive=False)
            zeroconf.unregister_service(service)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--listen", required=True, type=guest_address)
    parser.add_argument("--port", type=int, default=18080)
    parser.add_argument("--run-id", required=True, type=run_id)
    parser.add_argument("--duration", type=int, default=150)
    args = parser.parse_args()
    if args.duration < 1:
        parser.error("duration must be positive")
    serve(args.listen, args.port, args.run_id, args.duration)


if __name__ == "__main__":
    main()
