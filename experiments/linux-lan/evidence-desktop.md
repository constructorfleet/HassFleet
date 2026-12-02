# Desktop Linux bridge smoke

December 2, 2026, UTC. Docker Desktop 4.100.1 with Engine 29.9.3 on Linux arm64. Stock Home Assistant 2026.11.3 image digest `sha256:24e541ddae5818bf8eb27898b9ba00d0c344a655aa5097e9e9bd4b19356be847`. The fixture used the same image's Zeroconf dependency and an offline `websockets==17.4` wheel.

A fresh Core config enabled `frontend`, `config`, `network`, `zeroconf`, `ssdp`, and port 8123. Two containers ran on a dedicated bridge with IPv4 masquerading disabled and no published ports. Each disposable network namespace removed its default route before application start and gained only the explicit `224.0.0.0/4` route on `eth0`. Route setup used a lab-only `NET_ADMIN` capability. The application code and Core image were unchanged. Core onboarded a disposable admin via the stock HTTP API, then `discover.py` consumed the two stock WebSocket subscriptions.

The probe returned zero and printed the following records.

```json
{
  "run": "30585270b1",
  "core": "10.0.14.235",
  "mdns": {
    "name": "hassfleet-30585270b1._esphomelib._tcp.local.",
    "type": "_esphomelib._tcp.local.",
    "ip_addresses": ["10.0.14.236"]
  },
  "ssdp": {
    "name": "hassfleet-30585270b1",
    "location": "http://10.0.14.236:18080/30585270b1.xml",
    "st": "upnp:rootdevice"
  }
}
```

The preceding attempt with a Docker `--internal` bridge timed out after onboarding. The Core namespace's independent multicast receiver did not receive either fixture advertisement on that bridge. Keep that topology result separate from the successful smoke. Both disposable environments were removed after observation.

This run established the fixture and probe against stock Core on a synthetic IPv4 segment. Native Linux host networking, physical/bridged guest LAN multicast, concurrent Supervisor access, IPv6, Matter and Thread remain separate acceptance checks.

## Ownership witness

A separate `--internal` Desktop bridge with no published ports carried synthetic HTTP writes among isolated Linux containers. The protected witness allowed the actual connection source `10.0.14.235`, generation 1, then switched atomically to `10.0.14.237`, generation 2. The HTTP results were checked alongside these observations.

| Witness policy | Observed source | Submitted generation | HTTP | Witness decision |
| --- | --- | --- | --- | --- |
| Generation 1 | 10.0.14.235 | 1 | 200 | Accepted |
| Generation 1 | 10.0.14.237 | 2 | 403 | Wrong source |
| Generation 2 | 10.0.14.235 | 2 | 403 | Former source denied |
| Generation 2 | 10.0.14.237 | 1 | 403 | Stale generation denied |
| Generation 2 | 10.0.14.237 | 2 | 200 | Sole accepted successor |
| Missing policy file | 10.0.14.237 | 2 | 503 | Failed closed |

This passed the policy checks over real HTTP from distinct IPv4 sources. It did not simulate loss of Swarm management connectivity, storage or radio state. The witness container and bridge were removed after the assertions.
