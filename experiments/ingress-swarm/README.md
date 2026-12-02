# Native ingress across Swarm nodes

This experiment starts a disposable manager and worker inside the local Docker Desktop Linux VM. It checks stock Core and an ingress-capable stock app on different nested Docker nodes. The manager hosts Core and the gateway. The worker hosts File editor and a separate WebSocket echo fixture. All services use pinned images. They publish no host ports.

Run from this directory on macOS with Docker Desktop, Bash, and OpenSSL.

```sh
bash run.sh desktop-linux
```

The Docker Desktop Linux ARM64 run completed with all assertions passing. See the [sanitized transcript](evidence.txt).

The runner initializes Swarm only within the disposable nested daemons. The outer daemon runs only the named lab network and the two private Docker engines and removes those artifacts at exit. The infrastructure engines require privileged mode for nesting. Workloads have no Docker socket or device access. File editor receives a scratch mount. Core and the gateway share only the private reverse API socket volume. No production credentials or resources are required.

## Acceptance checks

| Surface | Expected evidence |
|---|---|
| Stock File editor | The gateway on a different node gets HTTP 420 from the unmodified app's stock source-IP policy. |
| Scoped relay | The image still runs unmodified when an explicit profile admits its gateway's current overlay task IP as a /32. A second peer on the same overlay still gets HTTP 420. |
| App identity | The File editor app token reads its own options, a sibling app token fails on that network, and the app token cannot read the Core-facing management route. The echo app separately authenticates and receives only its own options. |
| Core and reverse trust | A fresh stock Core creates a real owner and standard user. The gateway resolves active users and roles via the Core-provided Supervisor Unix socket without a reverse bearer token. |
| HA-authenticated HTTP | Core denies the standard user's request to create a File editor session. A valid standard-user cookie issued for the echo app produces HTTP 403 on File editor. Missing or invalid cookies yield HTTP 401, and the owner's cookie yields genuine File editor HTML. |
| HA-authenticated WebSocket | The standard user's echo session carries text and binary frames through stock Core, gateway, and the echo app on the other node. A cookieless channel receives no content. |

The gateway accepts ingress only on the Core-facing overlay and scopes app options to both an app token and its own recipient overlay. It accepts the official app ingress source policy's narrowest address override. DNS round-robin resolves direct task addresses. The test deliberately avoids routing mesh and blanket trust of an overlay CIDR. A new gateway task address requires explicit re-admission of that address and may cause a closed ingress window while the old profile is active.

The fixture implements only one File editor HTML route and an echo exchange. Core writes the downstream WebSocket upgrade before the gateway responds to its upstream upgrade. In the negative test, the unauthenticated echo request returned HTTP 401 without the upgrade, and the upgraded client saw a terminal protocol error without app frames. Browser subresources, streaming, reverse session refresh, automatic relay readdressing, and production trust headers are outside this fixture. A nested Swarm demonstrates cross-node behavior within a single Linux VM. Physical LAN discovery, physical failover, storage fencing, and broader ingress compatibility require separate tests.

[Core native ingress session](https://github.com/home-assistant/core/blob/92da9f154079459b9e547126f9bd9fce726de16a/homeassistant/components/hassio/websocket_api.py#L175-L242) · [Core HTTP/WebSocket ingress proxy](https://github.com/home-assistant/core/blob/92da9f154079459b9e547126f9bd9fce726de16a/homeassistant/components/hassio/ingress.py#L62-L186) · [Core reverse Unix socket](https://github.com/home-assistant/core/blob/92da9f154079459b9e547126f9bd9fce726de16a/homeassistant/components/http/__init__.py#L247-L263) · [Core user-list schema](https://github.com/home-assistant/core/blob/92da9f154079459b9e547126f9bd9fce726de16a/homeassistant/components/config/auth.py#L22-L33) · [Stock File editor config](https://github.com/home-assistant/app-configurator/blob/c4e65fcb0b2c7e21dcd5c730092bdb6a50991b37/configurator/rootfs/etc/configurator.conf#L2-L15) · [File editor environment override](https://github.com/danielperna84/hass-configurator/blob/dbc81a2219b1ee4884c1c05714a438aa4375827b/hass_configurator/configurator.py#L191-L206).
