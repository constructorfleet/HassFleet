# EMQX dashboard through stock Core ingress

The isolated run exited zero on 2026-12-03 UTC with Docker Desktop Engine 29.9.3 on Linux ARM64, stock Home Assistant Core 2026.11.3, and the Community EMQX app 0.10.1. The unmodified app image contains EMQX 6.3.1. The app index is `sha256:de30745971da9908460ca5430bfc3fe0428a3006fd9e764a8b7b2931fd47a48d`, its ARM64 image manifest is `sha256:4e991dc64e70ae8480e0a569caaa1b94a856548a58423a065080d5186827a075`, and the release source is `e0d0d4f3c65d0212347b093724d1b8a036f5578c`. [Pinned app release](https://github.com/hassio-addons/app-emqx/releases/tag/v0.10.1) · [Core image pin](../../docs/versions.md).

Run on the local Docker Desktop engine outside Swarm mode.

```sh
cd experiments/emqx
bash ingress.sh desktop-linux
```

Core and the lab relay share one internal bridge and a stock Core Supervisor Unix socket. The relay and EMQX share a second internal bridge. The workload receives only its own bearer and scratch mounts. The runner verifies that the dashboard has no published port and that Core cannot reach the constant backend port over the other bridge. Only the authenticated Core client can ask the relay to issue an ingress session. The relay resolves the user's active role through the real Core socket, checks the ingress cookie on each request, and sends bounded lab request paths to EMQX. Docker Engine access stays with the runner.

The stock image needs a reachable scoped Supervisor API before starting. The embedded Bashio calls `GET /addons/self/options/config` during S6 startup. Preseeding `/data/options.json` alone failed. The passing run used nonsecret options and waited for the relay listener before starting the app. The app's shell prints values assigned by `env_vars`, so this fixture supplies an empty list. [Pinned EMQX startup script](https://github.com/hassio-addons/app-emqx/blob/e0d0d4f3c65d0212347b093724d1b8a036f5578c/emqx/rootfs/etc/s6-overlay/s6-rc.d/emqx/run#L122-L152).

The stock Core WebSocket issued an owner session and refused to issue an EMQX session for a standard user. The reader received a session for the separate lab panel, and its cookie returned 403 against EMQX. Missing, invalid and expired cookies returned 401. The owner fetched genuine dashboard HTML and the JavaScript asset declared by that HTML through the Core ingress URL. EMQX's protected API still required a Dashboard bearer. The lab rotated the stock first-run password through the same ingress route and verified the old password failed. It then verified the new password could reach the protected API. Generated tokens and the rotated password stayed out of the transcript.

The workload bearer read its own startup options and received HTTP 403 for Supervisor management information. The runner verified cleanup left no labeled containers, networks or volumes, and Desktop remained outside Swarm mode.

The package's NGINX listener on 18083 accepts peers on any attached app network. Its backend binds to container loopback on port 18081. Extending this result to an MQTT network requires a relay or packet policy that preserves dashboard isolation while exposing only the admitted MQTT listener. Core's session request sends a user ID and does not send the app slug to Supervisor. The sibling-session denial in this lab exercises role checks across two panels. Same-user app-bound cookies, full browser behavior, EMQX WebSocket routes, app restart, and cross-node Swarm placement are separate acceptance checks. [Pinned NGINX config](https://github.com/hassio-addons/app-emqx/blob/e0d0d4f3c65d0212347b093724d1b8a036f5578c/emqx/rootfs/etc/nginx/servers/emqx.conf) · [Core's session command](https://github.com/home-assistant/core/blob/92da9f154079459b9e547126f9bd9fce726de16a/homeassistant/components/hassio/websocket_api.py#L218-L242).

## Startup capabilities

A temporary copy of the same ARM64 test appended these flags to the EMQX container's `docker run` command while keeping `no-new-privileges` enabled.

```text
--cap-drop ALL --cap-add CHOWN --cap-add SETUID --cap-add SETGID
--tmpfs /var/lib/nginx:rw,nosuid,nodev,noexec,mode=0755
```

The reduced profile passed the entire Core ingress test and exited zero within a normal 12-second Docker stop window. The tmpfs held only NGINX scratch files and used Docker's default size. With the packaged filesystem, both a zero-capability probe and a probe with the preceding three capabilities plus `KILL` failed when NGINX tried to create `/var/lib/nginx/body`. With the scratch mount, dropping `CHOWN`, `SETUID`, or `SETGID` individually caused the corresponding NGINX system call to fail and prevented the dashboard from responding. The successful three-capability run used neither `KILL` nor `DAC_OVERRIDE`. Swarm service mount semantics and AMD64 need their own verification.
