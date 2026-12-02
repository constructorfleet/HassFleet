# Native Core lifecycle on the two Linux guests

December 2, 2026. Run `0cfcd216` used Debian 13 guest VM 100 on pve01 as the Swarm manager and VM 101 on pve02 as the worker. Both nodes were Ready on the assigned VLAN before the run. No hypervisor operations were issued by this harness.

| Guest | LAN address | Verified Swarm node ID |
| --- | --- | --- |
| `hassfleet-phase0-core` | `10.0.14.50/24` | `x8b4ovkg9aqsji0dxhz64tdmn` |
| `hassfleet-phase0-worker` | `10.0.14.199/24` | `xtet5syxgbxmhwhmmxyghner5` |

The OCI pins match the existing lifecycle probe. The image was stock Core 2026.11.3 with bundled frontend 20261028.8, and the app was the official Mosquitto 7.1.3 image. Chromium reached the forwarded endpoint, but the QGA SSH path served the onboarding API in 4.7 seconds and the browser timed out before rendering the onboarding control. Linux browser acceptance remains open. The following lifecycle assertions ran through real stock Core owner onboarding, OAuth, WebSocket and HTTP from the disposable manager. The earlier nested experiment separately verified the stock browser rendering and actions.

## Network and authority

The Core UI INPUT rule was installed before either listener was present. Core could reach its external Supervisor gateway on loopback. Its assigned worker could reach Core and had no connection to that gateway on the manager's LAN address. The gateway could reach only the fixed lifecycle broker socket. The broker had the lab Engine socket and no network.

```text
Engine 29.9.3 linux/amd64
/hflc-0cfcd216-core network=host mounts=/config
/hflc-0cfcd216-gateway network=host mounts=/bootstrap /control /adapter/gateway.py
/hflc-0cfcd216-controller network=none mounts=/broker.py /control /lab /engine/docker.sock
LISTEN 0      128     127.0.0.1:18123 0.0.0.0:*
LISTEN 0      128     127.0.0.1:18082 0.0.0.0:*
LISTEN 0      128    10.0.14.50:18123 0.0.0.0:*
-A INPUT ! -s 10.0.14.199/32 -i ens18 -p tcp -m tcp --dport 18123 -m comment --comment hassfleet-0cfcd216-core-ui -j DROP
```

## App lifecycle and LAN reachability

```text
CORE WS PASS pinned Mosquitto appears in the native catalog API
CORE WS PASS install returns stopped state
CORE WS PASS configure writes and reads the admitted setting
CORE WS PASS start returns started state
CORE HTTP PASS authenticated app log contains actual startup marker
PASS native setting persisted in the runtime options file
TASK hassfleet-phase0-core Running Running 1 second ago
PASS real stock app loaded the saved option
PASS stock Core is reachable on its manager LAN address from the worker
PASS the manager LAN address exposes no Supervisor gateway
PASS signed-off worker exchanged authenticated MQTT traffic with the manager task
APP API PASS missing-bearer HTTP 401
APP API PASS own-options HTTP 200
APP API PASS sibling-cross-app HTTP 403
APP API PASS app-manager-scope HTTP 403
CORE WS PASS stop returns stopped state
CORE WS PASS uninstall removes app from native installed catalog
PASS uninstall removed the actual managed service
POST /addons/core_mosquitto/install 200
POST /addons/core_mosquitto/options/validate 200
POST /addons/core_mosquitto/options 200
POST /addons/core_mosquitto/start 200
GET /addons/core_mosquitto/logs 200
GET /addons/core_mosquitto/logs 200
GET /addons/core_mosquitto/logs 200
GET /addons/core_mosquitto/logs 200
GET /addons/core_mosquitto/logs 200
GET /addons/core_mosquitto/logs 200
POST /addons/core_mosquitto/stop 200
POST /addons/core_mosquitto/uninstall 200
```

A separate Phase 0 LAN fixture observed the assigned worker's mDNS and SSDP records through the same stock Core while the Mosquitto task and its app API were both running. The above worker test exchanged an authenticated MQTT retained marker on the isolated overlay. The identity checks applied to the admitted fixture routes. Token rotation, actual IPv6 multicast, Matter, ingress on this combined profile, and production fencing remain separate gates.

No credential values or raw app log records were retained here.

## Local quality gates

The guest identity contract, ShellCheck, Bash syntax, Ruff and Python syntax checks passed. The lifecycle exercised real Docker Swarm state and HTTP/WS contracts on the signed-off guests. Current image-admission requirements and prior scan results still apply.

## Teardown

The run's services, overlay, containers and scratch were removed. The exact LAN INPUT rule was deleted after confirming both listeners had stopped. Both guests' source staging directories and the workstation SSH tunnel were removed. The pinned image cache remained available to other approved lab lanes.
