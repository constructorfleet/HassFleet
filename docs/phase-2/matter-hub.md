# Matter Hub LAN pilot

HF-27 uses RiDDiX Home Assistant Matter Hub `2.1.0`. The stock app is the workload for this pilot, with a fresh Core instance, one synthetic entity and a disposable Matter controller. The system under test uses IPv6 and mDNS on one scoped test link. Its scope is discovery, commissioning, entity control and fabric persistence across a Swarm task replacement.

| Artifact | Pin |
| --- | --- |
| Matter Hub app source | [`1ce8234ac8c17fc526493e065a15d427e92a2bfc`](https://github.com/RiDDiX/home-assistant-matter-hub/releases/tag/v2.1.0) |
| App repository | [`287e0f0f866963a74a0ee465aa223cae5d26f37b`](https://github.com/RiDDiX/home-assistant-addons/blob/287e0f0f866963a74a0ee465aa223cae5d26f37b/hamh/config.yaml) |
| Stable manifest SHA-256 | `ca732befdf321f11f112b5f564b7010874ff5423aed250fddc2f35a330c1e755` |
| App OCI index SHA-256 | `b274b3258cc9ba84def87751fce405830b94c1025e7c3b1672d011785a81ffca` |
| Linux amd64 child SHA-256 | `944f9ce09f13b83dd2ba50345893805742134ff4a0c7581bc3798dc3cc69efed` |
| Linux arm64 child SHA-256 | `f0930e6490b85c8fb3b96a535275a9399046f4335de2a70e8e76a21d2781b992` |

## Catalog and startup contract

HassFleet fetched the pinned Community repository and parsed its stable, alpha and testing app manifests. An admission for the stable image digest still refused installation under the current runtime capabilities. `homeassistant_api`, `host_network`, `ingress`, the dynamic ingress port and the writable app configuration map are the relevant workload differences. Reproduce the check from the repository root.

```sh
uv run --locked python -m experiments.matter-hub.catalog_probe
```

The stock app starts with Bashio, asks Supervisor for the ingress port and uses `/config/data` for the persistent fabric. It refuses a Docker anonymous mount at `/config`. Its default Core connection reaches `http://supervisor/core` with the scoped app bearer. An optional user token selects a direct Core connection. The app dashboard's ingress trust includes a stock Supervisor source address assumption and needs its own native ingress qualification. [Pinned entrypoint](https://github.com/RiDDiX/home-assistant-matter-hub/blob/1ce8234ac8c17fc526493e065a15d427e92a2bfc/apps/home-assistant-matter-hub/addon.docker-entrypoint.sh)

## Production admission

**NO-GO for Matter Hub 2.1.0.** The pinned images ship `ws` 8.21.0 as an active backend dependency on the dashboard WebSocket. The vendor fixed the availability issue in 8.23.0. Review and rescan any replacement by platform digest. Native authenticated ingress, routed VLAN discovery and cross-node state ownership are still separate qualification gates. [Vendor advisory](https://github.com/websockets/ws/security/advisories/GHSA-37g9-w4hg-h9qr) · [Digest and scan evidence](../../experiments/matter-hub/security-scan.md)

## Lab network

Both existing Proxmox lab SSH endpoints timed out during preflight. The fallback is a disposable IPv6 bridge inside Docker Desktop's Linux VM. On this link, an Engine 29.0.4 nested Swarm task using the host network received an IPv6 link-local multicast datagram at `ff02::fb` from a separate Linux namespace. This establishes multicast transport for the fixture. Matter DNS-SD and commissioning use the stock app in the subsequent acceptance run.

## Acceptance

| Check | Expected evidence |
| --- | --- |
| Workload and state | Exact stock app image, explicit single node placement and a named writable `/config`. Fresh synthetic Core state, a scoped credentials path and no published dashboard. |
| Discovery | A second endpoint on the test link sees the real Matter commissioning advertisement and IPv6 address from the running app. |
| Commissioning and control | A fresh controller commissions the bridge and sends an On/Off command to a synthetic entity, observed independently through Core. |
| Replacement | The old task stops and a new task starts on the same node with the named volume. The existing controller fabric issues another command, and Core reports the corresponding state. |

Management follows the disposable lab boundary. Production image admission, routed VLAN discovery, physical controller interoperability and cross-node ownership require their own evidence. [Matter Hub connectivity guide](https://github.com/RiDDiX/home-assistant-matter-hub/blob/v2.1.0/docs-site/docs/guides/connectivity-issues.md)
