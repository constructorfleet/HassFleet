# EMQX disposable acceptance

HF-23 uses the published Home Assistant Community EMQX app image. Run these probes on local Docker Desktop with an inactive outer Swarm. All recorded workload executions use arm64. The [EMQX profile](../../docs/phase-2/emqx.md) records the source, store and image pins.

```sh
bash experiments/phase-one/run.sh desktop-linux --emqx
bash experiments/phase-one/run.sh desktop-linux --emqx-ingress
bash experiments/emqx/run.sh desktop-linux
bash experiments/emqx/run.sh desktop-linux --websocket
bash experiments/emqx/ingress.sh desktop-linux
```

- The controller lifecycle probe uses the real HassFleet CLI and its Core-facing Supervisor API. It installs the pinned app at zero replicas, starts it on a private overlay, configures a nonsecret log level and confirms task replacement. Synthetic clients test dashboard password rotation, MQTT authentication and a retained message before and after replacement. The probe restarts HassFleet with the same state and checks that the running task persists before stopping and uninstalling it.
- The two-node probe directly uses two disposable Swarm nodes to qualify the app workload separately. Its MQTT relay supplies only port 1883 to a synthetic LAN. It tests a clean handoff between nodes using disposable shared storage.
- The original bridge ingress probe runs stock Home Assistant Core and the pinned EMQX image on private bridges. It verifies the scoped Bashio credential, stock Core ingress authorization, dashboard HTML and asset retrieval, and the app's own login. See the [ingress evidence](ingress-evidence.md) and [MQTT handoff evidence](evidence-mqtt.md).

The `--websocket` variant adds the stock MQTT WebSocket listener through the same MQTT-only relay. It checks broker authentication, retained QoS 1 interoperability and handoff. [WebSocket evidence](websocket-evidence.md).

The integrated ingress probe runs stock Core against the HassFleet controller and the real EMQX Swarm task. It verifies the dashboard assets, stock SCRAM login, Overview reads and active-user revocation, with a separate control bridge and a private dashboard relay. [Controller ingress evidence](../phase-one/evidence-controller-ingress.md).

With the Playwright CLI `0.1.25` Chromium runtime installed, verify the rendered dashboard as well.

```sh
HASSFLEET_LAB_BROWSER=1 bash experiments/phase-one/run.sh desktop-linux --emqx-ingress
```

In the optional lane, Chromium signs into disposable Home Assistant, clicks Open Web UI, and verifies the embedded Overview and a successful `monitor_current` request. It enables and follows the native EMQX sidebar shortcut, verifies a fresh Core ingress session, then disables the shortcut and checks it remains absent after reloading. The sole host listener is a temporary relay to Core on an ephemeral loopback port.

The controller lab requires `emqx_lab: true`, the pinned manifest and image admission, and a distinct owner-only `emqx_token_file`. On the pinned manager, the harness provisions local `hf-<namespace>-emqx-data` and `hf-<namespace>-emqx-config` volumes with workload ownership labels. It starts a separate Bashio startup API at `supervisor:8080` on the internal overlay. The startup API accepts only the app credential and three read routes for startup. The test uses fresh synthetic configuration, paths and credentials. The nested Swarm and its volumes are discarded after each run.
