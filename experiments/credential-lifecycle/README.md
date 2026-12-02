# App credential and ingress session lifecycle

Run on macOS with Docker Desktop, OpenSSL and the local `desktop-linux` context.

```sh
bash run.sh desktop-linux
```

The runner creates a disposable two-node Swarm inside the Docker Desktop VM. The manager hosts pinned Core and the credential fixture. The worker hosts pinned File editor and a separate echo app. The fixtures use the catalog and private reverse Core socket from the [earlier Swarm experiment](../ingress-swarm/README.md). Core, File editor and each app-specific overlay have distinct identities. The runner publishes no ports and removes its labeled outer lab resources. Nested Engine containers are privileged for Docker-in-Docker. The workloads have regular task permissions and receive no Engine socket.

The Linux ARM64 nested Swarm run passed every assertion. See the [sanitized evidence](evidence.md).

## Acceptance checks

| Check | Observable result |
| --- | --- |
| App token admission after placement | Real File editor worker serves its startup options with its assigned bearer. Missing credentials return 401. An unknown bearer, sibling bearer on File editor's overlay and File editor bearer on the manager route return 403. |
| Rotation while old task lives | An operator-only atomic replacement of the fixture's credential file denies the still-running old task's bearer with 403. The actual replacement task starts on the worker and authenticates only with the current bearer. |
| Revocation without sibling disruption | Removing File editor's current bearer denies its live task, while the sibling echo task still reads its own options. |
| Session revocation | A real standard user opens the echo app, then the real Core owner deletes that user. Stock Core session validation and HTTP ingress both deny the old cookie before its configured expiry. |
| Session expiry | An active owner's cookie expires after a fixed 12 seconds. Stock Core session validation and asset access deny it, and a fresh session restores access. |
| Asset allowlist | Stock Core sends the owner File editor's exact CSS and JavaScript bytes from the pinned OCI. The same asset requests fail for a missing cookie and a valid standard user's cookie. The gateway admits precisely the two named files. |

The operator replaces the credential file inside the isolated manager, outside the rendered application API. The gateway reads one complete authority snapshot on each request and fails closed if the file is absent or malformed. Under the pinned Supervisor 2026.12.0 contract, missing bearer credentials use HTTP 401 and a supplied bearer with no matching principal uses HTTP 403. The integration test uses HTTP/TCP app credentials. Socket-only clients and per-app socket delivery, identity, and cleanup require separate evidence. [Pinned upstream middleware](https://github.com/home-assistant/supervisor/blob/8ee64eb99ba042c58a0321e11d3af9f88bce7599/supervisor/api/middleware/security.py#L360-L389).

The test verifies expired and revoked cookies on later HTTP requests and stock Core validation calls. Its separate WebSocket test covers authenticated echo and missing-cookie denial. Live-stream cancellation, replica-wide rotation, crash recovery, credential persistence, secret distribution, and unbounded session population remain outside the fixture. The short absolute TTL makes expiry observable. Upstream Supervisor uses sliding validation and a longer default TTL. [Pinned upstream session implementation](https://github.com/home-assistant/supervisor/blob/8ee64eb99ba042c58a0321e11d3af9f88bce7599/supervisor/ingress.py#L125-L171).

## File editor admission concern

The stock File editor wrapper supplies its app bearer to the embedded configurator as the HA API password. The configurator places that value in its rendered HTML, so browser access to the page also grants visibility into the app credential. The concern is limited to the app principal evidenced by these sources. Review the app's browser credential handling and privilege scope before admitting its full page to general ingress. This experiment admits only fixed static assets, denies the HTML entry point, and uses synthetic app credentials. [Pinned File editor startup](https://github.com/home-assistant/app-configurator/blob/c4e65fcb0b2c7e21dcd5c730092bdb6a50991b37/configurator/rootfs/etc/s6-overlay/s6-rc.d/configurator/run#L31-L39) · [Pinned configurator template rendering](https://github.com/danielperna84/hass-configurator/blob/dbc81a2219b1ee4884c1c05714a438aa4375827b/hass_configurator/configurator.py#L895-L916) · [Pinned UI template](https://github.com/danielperna84/hass-configurator/blob/dbc81a2219b1ee4884c1c05714a438aa4375827b/hass_configurator/dev.html#L662-L675).

## Local checks

```sh
python3 -m unittest discover -s . -p 'test_*.py'
ruff check .
ruff format --check .
shellcheck run.sh
```
