# EMQX compatibility profile

HF-23 uses Home Assistant Community EMQX `0.10.1`. The app source is `e0d0d4f3c65d0212347b093724d1b8a036f5578c`. The generated store manifest is pinned at Community Apps repository commit `8f6edd7051eeec606c0ae1f909a5bf3ccf1af9d1` with SHA-256 `67bc43e2519cc7b04acc1bb3a22b013ec2561f38c8f7474076f211117bb5b9be`. [App release](https://github.com/hassio-addons/app-emqx/releases/tag/v0.10.1) · [Store manifest](https://github.com/hassio-addons/repository/blob/8f6edd7051eeec606c0ae1f909a5bf3ccf1af9d1/emqx/config.yaml)

| OCI image `ghcr.io/hassio-addons/emqx` | SHA-256 |
| --- | --- |
| Index | `de30745971da9908460ca5430bfc3fe0428a3006fd9e764a8b7b2931fd47a48d` |
| linux/amd64 | `605401c62ea02e7b26c1e65407d952266fdab18c145e2cb7f8fcadc36d088809` |
| linux/arm64 | `4e991dc64e70ae8480e0a569caaa1b94a856548a58423a065080d5186827a075` |

The manifest requests host networking, streaming dashboard ingress, `addon_config:rw`, and an `ssl` mapping. The latter is read-only by default. The lab profile explicitly substitutes a private overlay and fixed placement. The stock entrypoint starts the broker with its data and stable node name under `/data/emqx`. It logs every Bashio `env_vars` value. HassFleet validates and persists the one nonsecret console log setting supported by this profile, and applies it as a container environment variable. The app retains its own dashboard authentication. [Pinned startup script](https://github.com/hassio-addons/app-emqx/blob/e0d0d4f3c65d0212347b093724d1b8a036f5578c/emqx/rootfs/etc/s6-overlay/s6-rc.d/emqx/run) · [App documentation](https://github.com/hassio-addons/app-emqx/blob/e0d0d4f3c65d0212347b093724d1b8a036f5578c/emqx/DOCS.md)

The dashboard is served on port `18083` inside the app network. The image's NGINX listener accepts connections from peers on that network. A production design needs dedicated gateway access so MQTT clients can reach their broker listener without direct dashboard access. The native dashboard relay and a routed MQTT endpoint have separate acceptance checks. Scope the dashboard to a stock Core authorized owner and require independent EMQX login. Use a fresh account secret and verify anonymous MQTT denial after bootstrap. [EMQX listener documentation](https://docs.emqx.com/en/emqx/latest/get-started/deploy/install.html)

## Admission

**Production NO-GO for Community app 0.10.1.** Both platform images contain withdrawn CA roots in the system and Erlang trust stores. The upstream EMQX fix is in 6.3.3. The released Community app still ships 6.3.1, and no patched Community app was available during the review. Fresh scans found 19 Critical and 211 High package matches on each platform. The admission record covers image provenance, the affected roots and replacement criteria. [Production admission decision](../evidence/emqx-admission.md) · [EMQX vendor advisory](https://github.com/emqx/emqx/security/advisories/GHSA-qxwr-jcff-c3wm)

## Lab results

| Check | Result |
| --- | --- |
| HassFleet controller on nested Swarm | Installed the real stock app from the pinned Community store manifest, started and configured it, verified that an unsafe option was denied, and recovered across controller replacement. Stop reached zero replicas and uninstall removed the service. The ARM64 test at `321c0e7` verified that an authenticated retained MQTT message and the rotated dashboard credential survived an app task replacement. |
| Workload isolation | The controller service uses two labeled local volumes for `/data` and `/config`, no published ports, and a private internal overlay. The running task showed `NoNewPrivs: 1` and `/var/lib/nginx` mounted `rw,nosuid,nodev,noexec`. The stock image needed `CHOWN`, `SETUID`, and `SETGID` with that scratch mount. |
| MQTT and clean handoff | Authenticated retained MQTT passed on a two-node ARM64 Swarm and through a synthetic LAN relay that exposed MQTT only. The replacement retained the node identity, dashboard password, MQTT user and message after the source stopped. [MQTT evidence](../../experiments/emqx/evidence-mqtt.md). |
| Native ingress | Stock Core authorized the owner to retrieve the real dashboard and a JavaScript asset through a separate lab relay on internal bridges. Missing, invalid, expired and wrong-role sessions were denied. EMQX also required its own dashboard login. [Ingress evidence](../../experiments/emqx/ingress-evidence.md). |

HF-24 adds EMQX dashboard ingress to the HassFleet controller on disposable Swarm. Stock Core exercises the dashboard through a trusted relay bound to the lab manager’s private IP. The lab verified stock SCRAM login and Overview API calls. Chromium signed into Core, opened EMQX via the native app-page control, enabled and used the sidebar shortcut, and verified that removing the shortcut survived a reload. Both navigation paths rendered the dashboard in the Home Assistant iframe with a fresh Core ingress session. It also verified role revocation and direct network denial. The EMQX dashboard retains its own authentication. The scoped Bashio startup API remains a separate lab component. [Integrated dashboard evidence](../../experiments/phase-one/evidence-controller-ingress.md).

MQTT over WebSockets passed through the dedicated broker relay, including authenticated retained QoS 1 traffic after clean Swarm handoff. WSS termination and production network qualification remain open, along with amd64 execution, physical LAN clients, production storage, partition fencing and backups. [WebSocket evidence](../../experiments/emqx/websocket-evidence.md). The clean handoff used shared scratch storage with independent proof that the source task stopped.

[Reproduction commands](../../experiments/emqx/README.md).

## Dashboard ingress configuration

Set `emqx_ingress` alongside the explicit `emqx_lab` profile to enable the controller's EMQX dashboard routes. Use these settings.

| Field | Value |
| --- | --- |
| `backend_url` | Exact HTTP origin of the trusted dashboard relay, using a private or loopback IPv4 address and explicit port. |
| `core_peer` | Exact private or loopback IPv4 address of Core on the controller network. |
| `core_socket` | Absolute controller path to Core's Supervisor Unix socket. Set `SUPERVISOR_CORE_API_SOCKET` in Core to its own path to the same socket. |

The native sidebar preference is stored with the installed app. Toggling it asks Core to refresh the panel over the Supervisor Unix socket. The controller checks its pinned EMQX service state before serving a dashboard request. Core authenticates the session command with its bearer. On the data route, HassFleet checks the Core peer, the ingress cookie and the user's current Core role. EMQX separately verifies its dashboard login. The relay reaches the broker's internal dashboard port through a dedicated route, while MQTT clients use their own network path. The proxy allows dashboard login and Overview, selected broker and topic reads, and bounded local password authentication management. The lab ties the configured static origin to its trusted relay. Service identity verification for a production relay remains open. Keep the Core socket restricted to the controller and keep the relay off the host's published ports. [Pinned Core ingress contract](https://github.com/home-assistant/core/blob/92da9f154079459b9e547126f9bd9fce726de16a/homeassistant/components/hassio/ingress.py#L57-L82).
