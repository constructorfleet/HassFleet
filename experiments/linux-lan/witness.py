"""Observe synthetic writes without contacting storage, radios, or production."""

import argparse
import json
import time
from datetime import UTC, datetime
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from lan import guest_address, run_id


class OwnershipWitness:
    """Check trusted guest policy against an observed source and generation."""

    def __init__(self, policy_file, run):
        self.policy_file = policy_file
        self.path = f"/{run}/write"

    def check(self, source, generation):
        try:
            policy = json.loads(self.policy_file.read_text())
            peer = guest_address(policy["peer"])
            active_generation = policy["generation"]
            if type(active_generation) is not int or active_generation < 1:
                raise ValueError("invalid generation")
        except (OSError, ValueError, TypeError, KeyError):
            return 503, "policy_unavailable"
        if source != peer:
            return 403, "peer_denied"
        if generation != active_generation:
            return 403, "generation_denied"
        return 200, "accepted"


def serve(address, port, witness):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(4)
            super().setup()

        def log_message(self, *_):
            # JSON evidence below records only known run and resource identifiers.
            pass

        def do_POST(self):
            if self.path != witness.path:
                self.send_error(404)
                return
            try:
                length = int(self.headers["Content-Length"])
                if not 1 <= length <= 100:
                    raise ValueError("invalid length")
                generation = int(self.rfile.read(length))
                if generation < 1:
                    raise ValueError("invalid generation")
            except (ValueError, OSError, TypeError):
                self.send_error(400)
                return
            source = self.client_address[0]
            status, outcome = witness.check(source, generation)
            event = {
                "utc": datetime.now(UTC).isoformat(),
                "peer": source,
                "generation": generation,
                "outcome": outcome,
            }
            print(json.dumps(event), flush=True)
            payload = json.dumps({"outcome": outcome}).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    with ThreadingHTTPServer((address, port), Handler) as server:
        server.serve_forever()


def write(address, port, source, run, generation, attempts, interval):
    all_accepted = True
    for attempt in range(attempts):
        client = HTTPConnection(address, port, source_address=(source, 0), timeout=3)
        try:
            client.request("POST", f"/{run}/write", str(generation).encode())
            response = client.getresponse()
            print(
                json.dumps({"attempt": attempt + 1, "status": response.status}),
                flush=True,
            )
            all_accepted &= response.status == 200
        except OSError as error:
            print(
                json.dumps({"attempt": attempt + 1, "error": type(error).__name__}),
                flush=True,
            )
            all_accepted = False
        finally:
            client.close()
        if attempt < attempts - 1:
            time.sleep(interval)
    return int(not all_accepted)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    server = commands.add_parser("serve")
    server.add_argument("--listen", required=True, type=guest_address)
    server.add_argument("--port", type=int, default=18081)
    server.add_argument("--run-id", required=True, type=run_id)
    server.add_argument("--policy", required=True, type=Path)
    writer = commands.add_parser("write")
    writer.add_argument("--address", required=True, type=guest_address)
    writer.add_argument("--port", type=int, default=18081)
    writer.add_argument("--source", required=True, type=guest_address)
    writer.add_argument("--run-id", required=True, type=run_id)
    writer.add_argument("--generation", required=True, type=int)
    writer.add_argument("--attempts", type=int, default=1)
    writer.add_argument("--interval", type=float, default=2)
    args = parser.parse_args()
    if args.command == "serve":
        serve(args.listen, args.port, OwnershipWitness(args.policy, args.run_id))
        return 0
    if args.generation < 1 or args.attempts < 1 or args.interval < 0:
        parser.error(
            "generation and attempts must be positive and interval nonnegative"
        )
    return write(
        args.address,
        args.port,
        args.source,
        args.run_id,
        args.generation,
        args.attempts,
        args.interval,
    )


if __name__ == "__main__":
    raise SystemExit(main())
