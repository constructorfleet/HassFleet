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

Production admission is open. On December 2, 2026, a remote Trivy `0.77.0` image scan reported 19 Critical and 212 High findings on each platform, counted by vulnerability ID, package, severity, and reported fixed version. The result describes image inventory. Reachability, publisher signatures and any exceptions require separate review. The image reports `MIT AND BUSL-1.1`. The app publisher describes the bundled Community License as single node. This profile exercises one broker replica. [App licensing and deployment notes](https://github.com/hassio-addons/app-emqx/blob/e0d0d4f3c65d0212347b093724d1b8a036f5578c/emqx/DOCS.md)

## Lab results

| Check | Result |
| --- | --- |
| HassFleet controller on nested Swarm | Installed the real stock app from the pinned Community store manifest, started and configured it, verified that an unsafe option was denied, and recovered across controller replacement. Stop reached zero replicas and uninstall removed the service. The ARM64 test at `321c0e7` verified that an authenticated retained MQTT message and the rotated dashboard credential survived an app task replacement. |
| Workload isolation | The controller service uses two labeled local volumes for `/data` and `/config`, no published ports, and a private internal overlay. The running task showed `NoNewPrivs: 1` and `/var/lib/nginx` mounted `rw,nosuid,nodev,noexec`. The stock image needed `CHOWN`, `SETUID`, and `SETGID` with that scratch mount. |
| MQTT and clean handoff | Authenticated retained MQTT passed on a two-node ARM64 Swarm and through a synthetic LAN relay that exposed MQTT only. The replacement retained the node identity, dashboard password, MQTT user and message after the source stopped. [MQTT evidence](../../experiments/emqx/evidence-mqtt.md). |
| Native ingress | Stock Core authorized the owner to retrieve the real dashboard and a JavaScript asset through a separate lab relay on internal bridges. Missing, invalid, expired and wrong-role sessions were denied. EMQX also required its own dashboard login. [Ingress evidence](../../experiments/emqx/ingress-evidence.md). |

The integrated controller run qualifies the fixed-placement lab app. Its Bashio startup API and the native ingress gateway are separate lab components. Wiring dashboard ingress into the controller, qualifying EMQX WebSockets, and testing amd64 execution, physical LAN clients, TLS, production storage, partition fencing and backups remain open. The controlled handoff used shared scratch storage with independent proof that the source task stopped.

[Reproduction commands](../../experiments/emqx/README.md).
