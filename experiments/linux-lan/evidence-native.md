# Two-guest VLAN 14 acceptance observations

December 2, 2026. Both disposable Debian guests ran amd64 Docker Engine 29.9.3. Their `ens18` interfaces were on VLAN 14 through `vmbr0` on separate hypervisors. Evidence timestamps are UTC.

| Guest | VM | IPv4 and interface | Swarm node |
| --- | --- | --- | --- |
| Core and manager | 100 on pve01 | `10.0.14.50/24` on `ens18` | `x8b4ovkg9aqsji0dxhz64tdmn` |
| App worker and discovery fixture | 101 on pve02 | `10.0.14.199/24` on `ens18` | `xtet5syxgbxmhwhmmxyghner5` |

## IPv6 link-local

The addresses were `fe80::66:4dff:fe89:9da0%ens18` on Core and `fe80::f6:abff:fec3:391a%ens18` on the worker. Each peer received 3/3 scoped ICMPv6 replies over `ens18`. Core-to-worker latency was 0.238–0.412 ms and worker-to-Core was 0.243–0.475 ms. Neither interface had a routed IPv6 address. IPv6 multicast, routed IPv6, commissioning, and Matter/Thread remain separate tests.

## IPv4 multicast capture

At 07:59:45–07:59:51 a receiver on the Core guest's `ens18` saw the worker advertise `hassfleet-v14-stock-core-1._esphomelib._tcp.local.` with PTR, SRV, TXT, and A records to `224.0.0.251:5353`, TTL 255. It also saw the SSDP datagram to `239.255.255.250:1900`, TTL 1. No listeners were placed on production hosts.

## Stock Core discovery while the app overlay was active

The worker's SSDP descriptor received an HTTP 200 request from `10.0.14.50` at 07:59:46. Stock Core 2026.11.3 used host networking. Its HTTP endpoint listened on `10.0.14.50:18123` and loopback, and the external Supervisor gateway listened on manager loopback port 18082.

At 08:03:18, `core-mosquitto` and `hflc-0cfcd216-app-api` both showed one of one tasks running. An independently authenticated stock admin WebSocket session on Core returned matching IPv4 mDNS and SSDP diagnostic records and exited successfully at 08:03:19. The isolated worker fixture and the pinned broker app were both active for this overlap.

```json
{
  "run": "v14-stock-core-1",
  "core": "10.0.14.50",
  "mdns": {
    "name": "hassfleet-v14-stock-core-1._esphomelib._tcp.local.",
    "type": "_esphomelib._tcp.local.",
    "ip_addresses": ["10.0.14.199"]
  },
  "ssdp": {
    "name": "hassfleet-v14-stock-core-1",
    "location": "http://10.0.14.199:18080/v14-stock-core-1.xml",
    "st": "upnp:rootdevice"
  }
}
```

## Synthetic ownership baseline

A pinned Python 3.13-slim image ran the witness writer as one Swarm task, `x79b0gl6bt1eetcv3qhb80z9l`, constrained to the worker by node ID. Its script bind mount was read-only. It ran as UID/GID 1000, dropped all capabilities, and had a read-only root filesystem. The independent manager witness listened on `10.0.14.50:18081`. Its policy admitted source `10.0.14.199` with generation 1.

The witness was accepting from the worker every two seconds. At 07:58:20 a premature request from `10.0.14.50` with generation 2 returned 403. The witness logged `peer_denied`.

## Control-plane loss and independent worker fence

At `08:06:25.820Z` the lab worker blocked only its own OUTPUT TCP traffic to `10.0.14.50:2377` with a uniquely labeled iptables rule. The HTTP effect witness remained reachable. At `08:06:40.867Z`, the manager marked the worker Down and showed the original task as desired Shutdown and observed Running. Its node-ID placement constraint held and the task list showed no successor. The witness accepted more writes from the old worker at `08:06:41.100Z`, `08:06:43.103Z`, and `08:06:45.106Z`.

The coordinator independently stopped worker VMID 101 on pve02. The stop request was recorded at `08:07:31.415Z` and the Proxmox VM status and QMP status both reported stopped at `08:07:33.715Z`. The witness recorded its last accepted old effect at `08:07:31.168Z`. The manager measured 291 accepted old effects at both `08:07:51.429Z` and `08:07:58.435Z`.

Only then did the operator remove the old labeled service, atomically promote the witness policy to source `10.0.14.50` and generation 2, and create one successor pinned to the manager node. The new task `p4sefrnzwvxj2av3ffsi4vo0e` made its first accepted write at `08:08:02.464Z`. The same source using stale generation 1 received HTTP 403 and the witness logged `generation_denied`.

The writer image was `docker.io/library/python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7`, with amd64 descriptor `sha256:e123d49d13f666b842ae2b925bf30703910481c67c89edc0a6b42e09d2b2168d`.

## Former worker reentry

The coordinator restarted VMID 101. The worker identified itself with the same Swarm node ID and source IPv4, and the named partition rule was absent after reboot. At `08:08:55.095Z`, the worker sent independent test requests with generations 1 and 2. Both returned HTTP 403. The manager's witness identified the former peer as `10.0.14.199` and denied it. By `08:09:21.138Z` the manager marked the worker Ready. It still counted 291 accepted old effects and continued accepting manager generation 2 writes.

The manager removed the labeled successor service, closed the witness listener, and verified no experiment service remained. The worker confirmed its discovery listener was closed. The two LAN staging directories were removed. The tested ownership boundary was a synthetic HTTP resource and independently verified VM power fencing. CephFS access and radio-side fencing require separate resource tests.
