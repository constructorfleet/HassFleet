# Matter Hub native package deployment acceptance

The isolated December 3, 2026 UTC run used Docker Desktop Engine 29.9.3 and two disposable Docker Engine 29.0.4 Swarm nodes on Linux ARM64. The Home Assistant Community Matter Hub package was version 2.1.0. The app was launched with its published `/init` and `/docker-entrypoint.sh`. The ARM64 entrypoint SHA-256 was `88f5bafb1a63d600a4b61948f82d6836eccb334a30d377203d90cd7df1c3c47a`, matching the upstream release source byte for byte. The OCI source and revision labels describe the inherited base image. The pinned app index and wrapper hash identify the tested artifact. [Upstream stable release](https://github.com/RiDDiX/home-assistant-matter-hub/releases/tag/v2.1.0) · [Pinned wrapper source](https://github.com/RiDDiX/home-assistant-matter-hub/blob/1ce8234ac8c17fc526493e065a15d427e92a2bfc/apps/home-assistant-matter-hub/addon.docker-entrypoint.sh).

| Pin | Value |
| --- | --- |
| App repository snapshot | `287e0f0f866963a74a0ee465aa223cae5d26f37b` |
| App manifest SHA-256 | `ca732befdf321f11f112b5f564b7010874ff5423aed250fddc2f35a330c1e755` |
| App OCI index | `sha256:b274b3258cc9ba84def87751fce405830b94c1025e7c3b1672d011785a81ffca` |
| ARM64 manifest used | `sha256:f0930e6490b85c8fb3b96a535275a9399046f4335de2a70e8e76a21d2781b992` |
| AMD64 manifest resolved | `sha256:944f9ce09f13b83dd2ba50345893805742134ff4a0c7581bc3798dc3cc69efed` |
| Stock Home Assistant Core 2026.11.3 | `sha256:24e541ddae5818bf8eb27898b9ba00d0c344a655aa5097e9e9bd4b19356be847` |

Start the lab using a fresh eight-hex-digit `RUN_ID`. Wait for `READY`, then run the scope probe and commissioner in a separate terminal. The commissioner signals the runner for an observed stop and replacement, then signals completion and teardown. Without `--commission`, the first command performs the deployment smoke and removes the lab after the one-device bridge is ready.

```sh
bash experiments/matter-hub/run.sh desktop-linux "$RUN_ID" --commission
bash experiments/matter-hub/run_check_scope.sh desktop-linux "$RUN_ID"
bash experiments/matter-hub/network-run.sh desktop-linux "$RUN_ID"
```

- The runner detached both engine namespaces from their temporary image-pull network before any workload started. Both remained attached only to the dedicated internal IPv6-capable LAN. The wrapper selected `eth0` and disabled IPv4 Matter advertising. Core and the scoped Supervisor fixture listened only on manager loopback. The commissioner approached the bridge from the separate worker namespace.
- The stock Core instance contained an initially-off template switch backed by a synthetic input boolean. A dedicated standard-user token could read the switch and was denied Core administration. An initial readiness attempt found the entity registry entry before the switch state was initialized. Waiting for the stock state resolved this.
- The stock wrapper retrieved its own Bashio options from the three-route fixture via an app bearer, and used the separate regular-user Core token over loopback. The live scope probe returned 401 for missing app credentials, 200 for its own options, and 403 for the same credential on the Supervisor management route. TCP connections from the worker to Core and the Supervisor fixture failed even when directed to the manager's literal ULA.
- The actual app task was placed on the qualified manager node with host networking inside that disposable Engine namespace. It had a single writable scratch bind at `/config`, no Docker socket, no published ports, and Docker `Privileged=false`. Both its effective and bounding capability sets were zero and `NoNewPrivs=1`.
- The API on the management path refused missing authentication. With lab-local Basic authentication, health reported Home Assistant connected and version 2.1.0. The authenticated fixture created a Matter bridge with exactly one exposed device and requested only an exact match of `switch.hassfleet_matter_test`. Pairing material traveled to the commissioner through separate protected scratch and stayed out of the transcript.
- The original Hub task exited on the still-reachable manager before the replacement was requested. A different task reused the same manager pin and scratch mapping. The runner removed the Hub service after the commissioner finished and waited for its task to exit before disposing of the labeled infrastructure.

The original run and a fresh replay from committed fixtures both exited zero. The fresh replay also passed the checked scope helper while the service was live. Independent Docker listings found no remaining run-owned containers, networks or volumes for either run. The outer Engine remained outside Swarm mode. The Bash syntax, ShellCheck, Ruff and lab guard tests passed.

This run qualified the native-package bootstrap and a controlled same-node replacement on a synthetic LAN. Physical LAN and Thread behavior, AMD64 execution, a production Supervisor token contract and production image admission remain separate.
