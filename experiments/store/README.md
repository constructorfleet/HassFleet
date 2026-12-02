# Stock Home Assistant app-store probe

**Result** — Home Assistant Core 2026.11.3 and its unmodified frontend 20261028.8 rendered the official Mosquitto 7.1.3 catalog entry under **Settings → Apps → App store**. Core and the external probe ran in separate containers on Docker Desktop Linux ARM64. The browser used Home Assistant's ordinary owner onboarding and read the available apps through Core. The Core user controls and Supervisor bearer stayed on their respective sides of that boundary. See [browser evidence](evidence/browser-store.txt), [request trace](evidence/supervisor-requests.txt), and [exact versions](evidence/versions.txt).

The browser assertion timed out before the probe was present. After onboarding, stopping the probe made the same test fail again and restarting only the probe restored the Mosquitto catalog card. Missing and incorrect API bearers produced 401, while a valid Core bearer received 200 from the store and 501 from the deliberately unavailable install endpoint. These checks cover the Core bearer only. Per-app identity, non-admin API policy, native app operations, authenticated app ingress, Swarm reachability, migration, and fencing require their own trials. [Offline browser result](evidence/browser-offline.txt), [restored browser result](evidence/browser-restored.json), [API assertions](evidence/api-denial.txt).

## Reproduce

Run this experiment with disposable Docker Desktop resources on Linux ARM64 and a local browser. The runner explicitly selects the `desktop-linux` Docker context, publishes the Core UI only on host loopback, and creates a separate internal Docker bridge for its Supervisor requests. It uses a fresh config volume and a random lab bearer. Its containers own no Docker sockets and its Supervisor probe runs with no capabilities. Use dummy lab credentials and leave analytics off during onboarding.

```bash
docker --context desktop-linux pull --platform linux/arm64 \
  ghcr.io/home-assistant/home-assistant@sha256:24e541ddae5818bf8eb27898b9ba00d0c344a655aa5097e9e9bd4b19356be847
./run.sh core
./run.sh supervisor
docker --context desktop-linux restart hassfleet-store-core
./tests/assert-api.sh
```

Open `http://127.0.0.1:18123/`, create the disposable owner, and complete stock onboarding. Browse to `http://127.0.0.1:18123/config/apps/available`. Expect **App store → Official apps → Mosquitto broker**, marked **Not installed**. The probe intentionally creates no app task.

To reproduce the browser assertion, open the lab in an isolated Playwright CLI browser, complete the same onboarding, then run the assertion. The run used Playwright CLI 0.1.25.

```bash
mkdir -p scratch
cd scratch
npx --yes --package @playwright/cli@0.1.25 playwright-cli -s=hassfleet-store open http://127.0.0.1:18123/
# Complete onboarding in the Playwright browser using CLI snapshots and controls.
npx --yes --package @playwright/cli@0.1.25 playwright-cli -s=hassfleet-store run-code "$(cat ../tests/assert-store.js)"
npx --yes --package @playwright/cli@0.1.25 playwright-cli -s=hassfleet-store close
cd ..
./run.sh cleanup
```

The assertion returns `"mosquittoCardVisible":true` on success. To repeat the offline control after onboarding, stop `hassfleet-store-supervisor` using the `desktop-linux` context, run the assertion and expect a timeout, then start the same container and repeat the assertion. Cleanup removes the experiment's labeled containers, two bridges and the lab config volume.

## Contract observations

- Stock Core auto-loads `hassio` when `SUPERVISOR` is present. The existing integration expects a host or host:port and adds `http://`. The built-in frontend uses Core's authenticated `supervisor/api` WebSocket command for both `GET /store` and `GET /addons`. The UI request arrived with `X-Hass-Source: core.websocket_api` after the Core bearer check. [Core onboarding setup](https://github.com/home-assistant/core/blob/92da9f154079459b9e547126f9bd9fce726de16a/homeassistant/components/hassio/__init__.py#L342-L495), [Core client](https://github.com/home-assistant/core/blob/92da9f154079459b9e547126f9bd9fce726de16a/homeassistant/components/hassio/handler.py#L31-L42), [frontend store client](https://github.com/home-assistant/frontend/blob/1ea5f1ab4f487eee3e4042099d3bc8806e0c68fa/src/data/supervisor/store.ts).
- Before onboarding, Core called `POST /supervisor/update` after ping. HTTP 400 signaled that an update was unavailable and allowed startup to continue. The subsequent initial refresh requested root, Core, Supervisor, OS, host, store, network, ingress panels, mounts, jobs and installed-app state. The catalog is keyed as legacy `addons` in this tested Core/frontend release pair. [Core setup code](https://github.com/home-assistant/core/blob/92da9f154079459b9e547126f9bd9fce726de16a/homeassistant/components/hassio/__init__.py#L440-L496), [observed methods and statuses](evidence/supervisor-requests.txt).
- Declining analytics still triggers `POST /supervisor/options` with `diagnostics: false`. Returning 501 prevented onboarding with **Failed to save: Unknown error**. A successful response for that exact payload let the same onboarding progress. Other option writes were declined and produced warnings. [Core preferences code](https://github.com/home-assistant/core/blob/92da9f154079459b9e547126f9bd9fce726de16a/homeassistant/components/analytics/analytics.py#L315-L334), [observed methods and statuses](evidence/supervisor-requests.txt).
- Fresh Core 2026.11.3 used HTTP port 80 inside the container. Connecting to container port 8123 during onboarding returned a 307 to port 80. The harness publishes host port 18123 directly to container port 80. [Core port-transition implementation](https://github.com/home-assistant/core/blob/92da9f154079459b9e547126f9bd9fce726de16a/homeassistant/components/http/server.py#L615-L653).

The probe has typed startup fixtures and a single catalog entry projected from the unmodified [upstream Mosquitto manifest](https://github.com/home-assistant/apps/blob/936fa57334ea784dc2aa75a0c02ac5a3e2136915/mosquitto/config.yaml). The fixture's SHA-256 is `6c01eca04baf9e2d817c27b9844117b8f869330db75f114e2642734a79de336a`. Its upstream repository uses [Apache-2.0](fixtures/LICENSE.apache-2.0). Probe version 0.0.0, `supported: false`, `hassos: null`, and empty host features are intentional. The bridge uses disposable plaintext HTTP. A distributed control interface needs transport, identity, and scope verification before reuse outside the lab.
