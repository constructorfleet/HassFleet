# EMQX dashboard through HassFleet and stock Home Assistant Core

Run from the integrated checkout with the local, inactive Docker Desktop engine.

```sh
bash experiments/phase-one/run.sh desktop-linux --emqx-ingress
```

On 2026-12-02 the arm64 run passed against HassFleet `b0050e0` with stock Home Assistant Core 2026.11.3 and Home Assistant Community app EMQX 0.10.1. The runner verified the pinned repository manifest bytes and installed the pinned image as a Swarm service through HassFleet. It also stopped and removed that service through HassFleet. The run used a disposable, single-node nested Swarm and an internal bridge for Core with separate addresses for Core and the controller. Core shared its reverse Supervisor Unix socket with the controller. The dashboard-specific test relay listened on the nested manager's private address and reached the broker service via its private overlay. The outer Docker host published no ports.

- Stock Core supplied native ingress metadata, admitted a lab owner and validated the owner's session. Core denied the standard user and refused missing and invalid session cookies. The authorized app HTML and JavaScript were served through the native ingress prefix, with unauthenticated asset access denied. HassFleet denied the valid Core bearer from a different peer.
- The EMQX dashboard required a distinct login. The client rotated the default password and confirmed the old value was rejected. The request flow then matched the pinned dashboard's SCRAM challenge and verification steps, checked the server signature, and read the protected current monitor, monitor history, metrics, nodes and stats routes used by Overview. [Pinned dashboard SCRAM client](https://github.com/emqx/emqx-dashboard5/blob/556f1210c1dd4042ded2bd188c1b644f1af4260a/src/api/scram.ts#L14-L40) · [SCRAM-SHA-256 test vector](https://datatracker.ietf.org/doc/html/rfc7677#section-3)
- A lab user with a temporary admin assignment established an ingress session. Removing that user through stock Core caused native session validation to fail and the remaining cookie to receive HTTP 403. The owner session still worked.
- The test hit the dashboard's status endpoint from the controller over the private relay, confirmed the Core container could not reach that relay directly, and confirmed a traffic peer on an unrelated nested overlay could not reach the dashboard task on port 18083.
- Cleanup inspection found no remaining containers, networks or volumes with the run label. Docker Desktop remained in inactive Swarm mode.

The HTTP and WebSocket client used stock Core's native APIs. The separate EMQX MQTT evidence covers authenticated broker traffic and an exclusive, stopped storage handoff between lab Swarm nodes. The integrated dashboard run had one Swarm node and used disposable local task data.

## Chromium dashboard

```sh
HASSFLEET_LAB_BROWSER=1 bash experiments/phase-one/run.sh desktop-linux --emqx-ingress
```

The optional Chromium run passed against HassFleet `28740a8`. The lab set up a fresh Home Assistant owner, then Chromium signed in through the stock Home Assistant login screen. Clicking **Open Web UI** on the EMQX app page navigated to `/app/a0d7b954_emqx`. Stock Home Assistant obtained its own owner ingress cookie and opened EMQX in the native iframe. Signing into the stock EMQX dashboard rendered the Overview stats grid and returned a successful metrics response through Core. The HTTP check independently verified feature discovery with and without the dashboard bearer.

The shortcut was initially absent. Turning on **Show in sidebar** added it without a page reload. Selecting the shortcut navigated to `/a0d7b954_emqx`, created a fresh Core ingress cookie, and displayed Overview in the iframe. Turning the preference off removed the shortcut, and reloading confirmed it stayed disabled. The browser reached only an ephemeral loopback listener relaying to the lab Core instance. Core, HassFleet and EMQX had no published ports. [Pinned dashboard Overview view](https://github.com/emqx/emqx-dashboard5/blob/556f1210c1dd4042ded2bd188c1b644f1af4260a/src/views/Dashboard/Overview.vue#L1-L5)

The native browser run returned exit 0 after HassFleet stopped and uninstalled EMQX. An earlier run with an intentionally failing browser assertion returned exit 1 after app teardown. Both runs left zero containers, networks or volumes with their run label. Production network and deployment behavior remain outside this result.
