# Matter Hub LAN pilot

**Lab pass for the pinned app on one Swarm node.** Stock Core confirmed Matter On/Off commands before and after a clean task replacement with the existing fabric. Production installation remains blocked for this release.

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

Both existing Proxmox lab SSH endpoints timed out during preflight. The fallback is a disposable IPv6 bridge inside Docker Desktop's Linux VM. On this link, an Engine 29.0.4 nested Swarm task using the host network received an IPv6 link-local multicast datagram at `ff02::fb` from a separate Linux namespace. This establishes multicast transport for the fixture. The acceptance run used the stock app’s Matter DNS-SD and a second Linux namespace as its commissioner.

## Reproduce the lab

From the repository root, run this on a local ARM64 Docker Desktop Engine with Swarm inactive. Choose a fresh eight-character hexadecimal run ID. The runner creates two nested Engines, loads the pinned images, disconnects temporary registry access, and checks the isolated LAN before starting Core or the app.

```sh
bash experiments/matter-hub/run.sh desktop-linux 8f227a46 --commission
```

When the first terminal prints `READY`, run the app identity check and the Matter.js commissioner from a second terminal with the same run ID.

```sh
bash experiments/matter-hub/run_check_scope.sh desktop-linux 8f227a46
bash experiments/matter-hub/network-run.sh desktop-linux 8f227a46
```

The Hub ran its original `/init` and entrypoint with all Linux capabilities dropped, no new privileges, no Docker socket and no published ports. The workload used a dedicated writable `/config` backed by the lab volume. A loopback fixture supplied Bashio's startup options and dynamic port. It accepted the Hub’s bearer for its own startup options, rejected a missing bearer and denied a Supervisor management call. The commissioner namespace could reach Matter over IPv6, while Core and the fixture listened only on loopback. The Hub used its supported direct Core connection with a short-lived token for a fresh nonadmin account. Stock Core denied an admin command from that account. The Hub's authenticated local API configured the bridge and rejected an unauthenticated request. Native HA dashboard ingress and the Supervisor-to-Core app token path still require their own qualification.

## Acceptance

| Check | Observed result |
| --- | --- |
| Workload and state | **Pass.** Stock ARM64 Core and Matter Hub ran on the pinned Swarm node. The Hub had one writable app-specific `/config` and no published ports. |
| Discovery | **Pass.** The separate commissioner selected the unique IPv6 Matter advertisement on UDP 5540. |
| Commissioning and control | **Pass.** Matter.js commissioned the bridge on a fresh fabric and established a secure session. Matter On changed the switch from `off` to `on` in Core. |
| Replacement | **Pass.** The old task exited on the reachable node before Swarm started a different task there against the same `/config`. A fresh commissioner process used saved fabric state, rediscovered the same node and turned the switch `off` in Core without pairing again. |
| Cleanup | **Pass.** The runner removed the app service, waited for its task to exit and cleaned up only its labeled lab resources. |

The clean replay used Core `2026.11.3`, Linux Engine `29.0.4` and Matter.js `0.16.11`. [Deployment and cleanup evidence](../../experiments/matter-hub/run-evidence.md) · [Commissioning and control transcript](../../experiments/matter-hub/network-evidence.md)

Native dashboard ingress, routed VLAN discovery, physical controller interoperability and cross-node storage ownership remain open. The same-node test exercised a confirmed stop before replacement. Production ownership during a partition requires independent fencing. [Matter Hub connectivity guide](https://github.com/RiDDiX/home-assistant-matter-hub/blob/v2.1.0/docs-site/docs/guides/connectivity-issues.md)
