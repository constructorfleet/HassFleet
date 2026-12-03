# EMQX MQTT and storage acceptance

The December 2, 2026 run used the stock Home Assistant Community EMQX 0.10.1 app with EMQX Enterprise 6.3.1 and its Community License. The two pinned Docker Engine 29.0.4 daemons ran on Linux ARM64 within Docker Desktop. The image label matched source revision `e0d0d4f3c65d0212347b093724d1b8a036f5578c`. The runner verified that the image declares no anonymous volumes. [Pinned release](https://github.com/hassio-addons/app-emqx/releases/tag/v0.10.1) · [Pinned image build](https://github.com/hassio-addons/app-emqx/blob/e0d0d4f3c65d0212347b093724d1b8a036f5578c/emqx/Dockerfile).

The OCI index digest is `sha256:de30745971da9908460ca5430bfc3fe0428a3006fd9e764a8b7b2931fd47a48d`. It contains Linux ARM64 `sha256:4e991dc64e70ae8480e0a569caaa1b94a856548a58423a065080d5186827a075` and Linux amd64 `sha256:605401c62ea02e7b26c1e65407d952266fdab18c145e2cb7f8fcadc36d088809`. This run executed ARM64.

The broker task used a dedicated internal overlay, three explicit s6/NGINX capabilities, NoNewPrivileges, writable scratch mounts at `/data` and `/config`, read-only scratch `/ssl`, and a private NGINX tmpfs. A separate internal synthetic LAN connected through a relay restricted to MQTT TCP 1883. The relay offered no dashboard connection. Neither the broker nor relay published any host port. The runtime held one broker task at a time and used the same disposable Docker volume on both nested nodes.

```text
PASS stock image starts on its private overlay with scoped mounts and no published ports
PASS rotated the stock dashboard login and enabled built-in MQTT authentication
PASS setup verified authenticated retained MQTT and denied missing/wrong credentials
PASS read verified authenticated retained MQTT and denied missing/wrong credentials
PASS synthetic LAN uses its MQTT-only relay while dashboard remains private
PASS source node stayed reachable and old broker task exited before handoff
PASS verify verified authenticated retained MQTT and denied missing/wrong credentials
PASS read verified authenticated retained MQTT and denied missing/wrong credentials
PASS clean worker replacement retains EMQX identity, dashboard password, MQTT user and message
PASS removed all run-owned outer containers, data volume and network
```

The runner exited 0. An independent Docker listing found zero remaining labeled lab containers, networks or volumes. The test exercised clean handoff rather than crash recovery and used a shared scratch volume inside a single Linux VM. A production storage backend, fencing, TLS, routed physical LAN traffic, and amd64 behavior require separate evidence. This run exercised the stock dashboard API for credential rotation and persistence. Native Home Assistant dashboard ingress and controller-managed lifecycle have separate tests.
