# File editor ingress feasibility probe

Run on Docker Desktop for macOS using the local `desktop-linux` context. Both harnesses create labeled networks and disposable containers. They use the stock File editor image and its normal entrypoint, scratch storage for `/homeassistant`, no device mappings and no host-published app port. The fixture credentials expire with the experiment. The fixture is for isolated research.

## Backend source ACL

```sh
bash test.sh
```

The File editor manifest enables ingress. Its packaged server listens on 8099 and admits loopback or the official Supervisor proxy address `172.30.32.2`. The embedded upstream configurator parses `HC_ALLOWED_NETWORKS` as a comma-separated list. These tests keep the app image unchanged and vary one runtime setting. [Pinned app manifest](https://github.com/home-assistant/apps/blob/936fa57334ea784dc2aa75a0c02ac5a3e2136915/configurator/config.yaml#L9-L20) · [Container ACL](https://github.com/home-assistant/app-configurator/blob/c4e65fcb0b2c7e21dcd5c730092bdb6a50991b37/configurator/rootfs/etc/configurator.conf#L2-L15) · [Configurator env settings](https://github.com/danielperna84/hass-configurator/blob/dbc81a2219b1ee4884c1c05714a438aa4375827b/hass_configurator/configurator.py#L191-L206).

In the stock test, the app serves local HTTP but rejects a separate relay source. In the explicit profile, add just the relay's current address with a `/32` mask. The relay then obtains genuine File editor HTML while a separate peer receives a denial. The reported HTTP 420 is this backend's policy response. [Configurator access response](https://github.com/danielperna84/hass-configurator/blob/dbc81a2219b1ee4884c1c05714a438aa4375827b/hass_configurator/configurator.py#L483-L495).

This isolates the ingress source-address contract. On Swarm, service VIP selection, overlay peer identity, and relay readdressing or rescheduling require separate evidence. Never widen the ACL to a shared app network.

## Stock HA session and HTTP forwarding

```sh
bash run-native.sh desktop-linux
```

This script reads the sibling `store` startup fixture and starts separate fresh Core, gateway, and File editor containers. An integration test inside Core obtains a fresh HA user token through Core onboarding and authenticates to the actual Core WebSocket. It requests a native ingress session, supplies the resulting cookie over the stock Core HTTP route, and verifies File editor HTML. It also checks WebSocket authentication denial and missing or invalid ingress cookies. The gateway uses a scoped File editor token for bootstrap options and a separate Core token for creating sessions. [Stock Core session command](https://github.com/home-assistant/core/blob/92da9f154079459b9e547126f9bd9fce726de16a/homeassistant/components/hassio/websocket_api.py#L218-L242) · [Stock Core HTTP route](https://github.com/home-assistant/core/blob/92da9f154079459b9e547126f9bd9fce726de16a/homeassistant/components/hassio/ingress.py#L62-L105).

The gateway implements only a short-lived lab session and the single File editor HTML route. Upstream Supervisor user resolution and revocation, non-admin policy, asset streaming, WebSocket app traffic, all manifest mounts, and Swarm routing remain separate acceptance checks. File editor requests broad writable mounts and must be scoped to scratch for this probe.
