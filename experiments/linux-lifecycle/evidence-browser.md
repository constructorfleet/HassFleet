# Native stock browser lifecycle inside the Linux manager

December 2, 2026. Run `8df89a9a` used the same authorized Debian 13 guests and isolated Swarm as the [native Core API run](evidence.md). Headless Chromium ran in the manager guest as UID 65534 with its sandbox enabled. It reached host-networked Core through local loopback. The operator used SSH for command output and independent Engine checks.

The complete lifecycle passed through the native Home Assistant UI. Chromium completed stock owner onboarding, signed back in when the automation restarted, and used the same Core config and Swarm state for install through uninstall. Playwright observed a successful stock Core WebSocket response correlated to each lifecycle mutation. Independent Swarm checks verified the actual managed service state.

## Pinned inputs and authority

- Core 2026.11.3 and bundled frontend 20261028.8, OCI index `sha256:24e541ddae5818bf8eb27898b9ba00d0c344a655aa5097e9e9bd4b19356be847`.
- Mosquitto 7.1.3, official app manifest from `936fa57334ea784dc2aa75a0c02ac5a3e2136915`, OCI index `sha256:f126117ec9499f6b872f746255d68a7b44398ac1181dae47cc5ef39d2ffefcc1`.
- Playwright Core 1.62.0, package SHA-512 in base64 `nsNRyq0r2zsG8AcRHWknc9QRA5XCueC7gWMrs+Gx2tlZn9hcl8zudfh00lhJPY1DE7NmZ6bDsT9g2yey8mXljA==`. The signed Debian package versions and actual listen addresses are below.

```text
Engine 29.9.3 linux/amd64
chromium	156.0.8078.114-1~deb13u1
chromium-sandbox	156.0.8078.114-1~deb13u1
nodejs	20.19.2+dfsg-1+deb13u3
v20.19.2
Chromium 156.0.8078.114 built on Debian GNU/Linux 13 (trixie)
Browser UID 65534; package playwright-core 1.62.0
/hflc-8df89a9a-core host mounts=/config
/hflc-8df89a9a-gateway host mounts=/bootstrap /control /adapter/gateway.py
/hflc-8df89a9a-controller none mounts=/broker.py /control /lab /engine/docker.sock
LISTEN 0      128     127.0.0.1:18123 0.0.0.0:*
LISTEN 0      128     127.0.0.1:18082 0.0.0.0:*
LISTEN 0      128    10.0.14.50:18123 0.0.0.0:*
-A INPUT ! -s 10.0.14.199/32 -i ens18 -p tcp -m tcp --dport 18123 -m comment --comment hassfleet-8df89a9a-core-ui -j DROP
```

The stock UI required user confirmation of the fresh Core HTTP settings before clicks could reach the app store. The driver allowed the approved 18123 and assigned listen values and used the built-in Confirm control. The guest UI firewall was installed before startup and allowed the assigned worker on the LAN. [Stock HTTP trial dialog](https://github.com/home-assistant/frontend/blob/1ea5f1ab4f487eee3e4042099d3bc8806e0c68fa/src/dialogs/http-pending-config/dialog-http-pending-config.ts#L253-L297).

## Lifecycle evidence

The three transcript segments below came from the successful fixture's onboarding, install and configure-through-uninstall browser sessions. Only fixed pass messages and sanitized route/status lines were retained.

```text
BROWSER PASS onboard
BROWSER PASS accepted the approved stock HTTP listener trial
BROWSER PASS login
BROWSER PASS install
PASS exact stock app image and stopped service observed by manager
BROWSER PASS login
BROWSER OPTION before require_certificate=false
BROWSER OPTION saved require_certificate=true via accepted Core WebSocket
BROWSER PASS configure
PASS native setting persisted in the runtime options file
BROWSER PASS start
TASK hassfleet-phase0-core Running Running 8 seconds ago
PASS real stock app loaded the saved option
BROWSER PASS logs
BROWSER PASS stop
PASS the reachable owner has no running app task
BROWSER PASS remove
PASS uninstall removed the actual managed service
BROWSER PASS catalog-reset
```

The worker independently reached the manager's Core LAN address, received no connection to the management gateway at that address, and exchanged authenticated MQTT with the real app over the private overlay. A separate IPv6 observer recorded the assigned worker's mDNS and SSDP in stock Core diagnostics at about 08:40 UTC while Mosquitto and the app-facing API were both running. These results apply to the scoped lab profile and admitted app.

```text
PASS stock Core is reachable on its manager LAN address from the worker
PASS the manager LAN address exposes no Supervisor gateway
PASS signed-off worker exchanged authenticated MQTT traffic with the manager task
```

## API trace and cleanup

```text
POST /addons/core_mosquitto/install 200
POST /addons/core_mosquitto/options/validate 200
POST /addons/core_mosquitto/options 200
POST /addons/core_mosquitto/options/validate 200
POST /addons/core_mosquitto/start 200
GET /addons/core_mosquitto/logs 200
GET /addons/core_mosquitto/logs/follow 200
POST /addons/core_mosquitto/stop 200
POST /addons/core_mosquitto/uninstall 200
PASS removed the signed-off run resources
PASS browser, scoped listeners, runtime state, profile, Playwright package and firewall rule cleaned
PASS worker browser-run staging cleaned
```

The browser profile and extracted Playwright package were removed. The signed Debian Chromium and Node packages stayed installed on the disposable manager. Tests passed for native WebSocket acknowledgement correlation, assertion VM compatibility, and rejection of unexpected HTTP trial values. Bash, ShellCheck, Ruff, Node syntax and scoped secret scanning also passed.
