# Native Mosquitto lifecycle on a disposable Swarm

This Phase 0 experiment connects stock Home Assistant Core 2026.11.3 and bundled frontend 20261028.8 to an external Supervisor contract fixture. The browser uses the native UI to install, configure, start, read logs, stop, and uninstall the pinned Mosquitto 7.1.3 app. The December 2, 2026 run independently verified Swarm service creation, runtime option consumption, task state, MQTT traffic from the worker, shutdown and removal. The browser rendered the real startup log marker and offered Install again after removal. [Sanitized run transcript](evidence.txt).

## Reproduce

Use Docker Desktop for macOS on ARM64, Bash, Ruby, OpenSSL, curl, Node.js and a Playwright Chromium installation. The runner checks the local Desktop socket and pins the same images as the [store](../store/README.md) and [Swarm](../swarm/README.md) experiments. It uses a random browser session, a loopback-only HA port, two disposable nested daemons and fresh credentials. Cleanup deletes the run's generated resources.

```sh
docker --context desktop-linux pull --platform linux/arm64 \
  ghcr.io/home-assistant/home-assistant@sha256:24e541ddae5818bf8eb27898b9ba00d0c344a655aa5097e9e9bd4b19356be847
npx --yes --package @playwright/cli@0.1.25 playwright-cli install-browser chromium
bash experiments/lifecycle/run.sh desktop-linux
```

The broker Unix interface also has a contract test that runs without a Docker daemon inside the test container. It uses a local synthetic Engine endpoint and checks service lookup plus refusal of generic Engine routes and caller-supplied install specifications.

```sh
docker --context desktop-linux run --rm --network none --read-only --tmpfs /tmp \
  --cap-drop ALL --security-opt no-new-privileges \
  --mount "type=bind,source=$PWD/experiments/lifecycle,target=/probe,readonly" \
  --workdir /probe --entrypoint python \
  ghcr.io/home-assistant/home-assistant@sha256:24e541ddae5818bf8eb27898b9ba00d0c344a655aa5097e9e9bd4b19356be847 \
  -B -m unittest -v test_broker
```

## Boundaries and observations

- The Core-facing gateway runs on a separate Docker bridge and accepts the Core bearer. It recognizes only the pinned slug and admitted lifecycle routes. The gateway receives a broker Unix socket whose HTTP surface accepts fixed verbs and one Boolean. The controller holds the lab Engine socket and runs with network disabled. Only the disposable DinD containers need privileged mode.
- Mosquitto runs on a private overlay with its own scoped app API credential. The app API reuses the sibling experiment's bounded routes and receives only the read-only options directory. Mosquitto's options file is mounted read-only inside its private writable data path. The only native setting this fixture admits is the official optional `require_certificate` Boolean. The runner uses a disposable self-signed certificate to activate the stock TLS listener and checks the setting in the rendered broker config. The data-plane smoke uses the separate plain MQTT listener. Local MQTT login material stays in the lab options file and the browser receives only the Boolean.
- Installed state is read from the real Engine service and local task state. Start and stop change desired replicas and wait on the reachable owning Engine. Placement stays fixed to the nested manager. A second node exercises the actual MQTT overlay. The fixture keeps synthetic data until harness cleanup after removing the service.
- An earlier disposable trial observed the upstream Mosquitto auth plugin logging credential-derived data in debug mode. The admitted configuration keeps debug disabled. The evidence records lifecycle assertions and route statuses without raw app logs or credentials. [Pinned image template](https://github.com/home-assistant/app-mosquitto/blob/d08790bb7a9f6b0d477f8ec39df9a87f396dfe67/mosquitto/rootfs/usr/share/tempio/mosquitto.gtpl#L38-L41).
- The native Log tab uses the plain and follow paths. The fixture serves bounded snapshots of actual Swarm service logs on both. Live log follow, metrics, upgrades, arbitrary schemas, event callbacks, Core LAN discovery, ingress on Swarm, CephFS, partition recovery and physical fencing require separate tests. The prior lab vulnerability findings and image-admission gate still apply.

[Native lifecycle frontend methods](https://github.com/home-assistant/frontend/blob/1ea5f1ab4f487eee3e4042099d3bc8806e0c68fa/src/data/hassio/addon.ts#L207-L300) · [Official Mosquitto manifest](https://github.com/home-assistant/apps/blob/936fa57334ea784dc2aa75a0c02ac5a3e2136915/mosquitto/config.yaml) · [Project feasibility report](../../docs/phase-0.md).
