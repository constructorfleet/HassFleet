# HF-13 stock browser acceptance

The December 2, 2026 run exercised the unmodified Home Assistant Apps UI against the Phase 1 HassFleet controller. It used executable source at `2526116`, stock Core `2026.11.3` from the [pinned OCI index](../../docs/versions.md), bundled frontend `20261028.8`, Playwright CLI `0.1.25`, Docker Desktop Engine `29.9.3` on Linux arm64 and one disposable nested Engine `29.0.4` manager. Both app releases used the [existing pinned whoami OCI indexes](README.md#phase-1-isolated-controller-smoke).

```sh
bash experiments/phase-one/run.sh desktop-linux --browser
```

| Native browser action | Independent observation |
| --- | --- |
| Onboard a fresh owner and open the stock Apps store. | Core used the private controller loopback endpoint. Direct calls with missing or incorrect credentials were denied and left the Swarm empty. |
| Install the synthetic app from its store card. | The manager had one service at zero replicas with the approved v1.10.4 digest. Its only network was the private overlay, and the task spec omitted mounts, published ports and added capabilities. |
| Start the app and open its Log tab. | A running task accepted HTTP on the private overlay. The native log request succeeded and the browser rendered the app's startup line. |
| Restart from the app's Info tab. | The manager replaced the task and advanced its generation once. |
| Reload after the controller is replaced. | Before the browser reload, the same running task, generation and installed version survived cold controller replacement. Lab Core restarted against its existing configuration to refresh its update entity. The same owner browser session showed v1.10.4 installed and v1.11.0 available. |
| Install the update from the native update dialog. | The manager advanced one generation and ran a new task pinned to the approved v1.11.0 digest. The browser showed v1.11.0 installed. |
| Stop, uninstall, and return to the store. | The manager reached zero replicas with no running app container, then removed the service. The store card again offered Install. |

The browser-mode run exited zero. The original direct HTTP smoke also exited zero. The outer Desktop engine stayed outside Swarm mode and the run-owned resources were cleaned up. Unit, format, lint, shell and secret checks passed. This acceptance covers the fixed-placement synthetic app profile. Runtime options delivery, ingress, persistent mappings, LAN discovery and failover use separate acceptance gates. OCI vulnerability scans were carried forward from the [same fixture digests](../../docs/phase-1.md#december-2-validation).
