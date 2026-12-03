# Phase 1 isolated controller smoke

Run from an integrated HassFleet checkout with Python 3, uv and local Docker Desktop. The runner installs the project's hash-pinned runtime wheels into the disposable lab volume. Explicitly provide the Desktop context name.

```sh
bash experiments/phase-one/run.sh desktop-linux
```

The outer engine guard requires the local Desktop Unix endpoint, an inactive outer Swarm and an identifiable engine. The runner creates one privileged Docker-in-Docker manager in a unique local bridge scope, and issues all Swarm operations inside that manager over its own Unix socket. The controller runs in a separate container with network mode `none`, a loopback listener and the nested socket in a dedicated volume. The socket grants that trusted lab process authority over the disposable manager. The HTTP probe enters through the controller container's loopback. The app has a dedicated internal overlay and no published ports, manager socket or mounts.

The suite creates a synthetic local catalog snapshot and an owner credential in a run-owned volume. It checks:

1. Store recognition and rejection of missing and incorrect bearer writes.
2. Install at zero replicas with the expected image and overlay, outside host exposure.
3. Start, actual nested task, HTTP over the private overlay, and a startup log from the real app.
4. A new running task and one generation increment after restart.
5. Cold controller replacement with the same state volume and existing app task.
6. Update to the separately admitted second digest with a new task and generation.
7. Stop to zero with no active container, then remove while the store entry remains discoverable.

The local fixture uses content-derived 40-hex revision markers and a nonresolving repository URL. Repository fetch is a separate check.

| Binary fixture | OCI index |
| --- | --- |
| Traefik whoami v1.10.4 | `sha256:1699d99cb4b9acc17f74ca670b3d8d0b7ba27c948b3445f0593b58ebece92f04` |
| Traefik whoami v1.11.0 | `sha256:200689790a0a0ea48ca45992e0450bc26ccab5307375b41c84dfc4f2475937ab` |

These pins exercise the lifecycle with the publisher's default command in a disposable environment. They do not admit an app for deployment. [Publisher source](https://github.com/traefik/whoami).

The exit handler removes only outer objects tagged with the current run label, and checks the outer engine identity before cleanup. Nested services, images and state are destroyed with the nested manager's lab volume. Official outer base images can remain in the Docker cache.

To check the Docker boundary independently of the integrated controller:

```sh
python3 -m unittest discover -s experiments/phase-one
shellcheck experiments/phase-one/run.sh
ruff format --check experiments/phase-one
ruff check experiments/phase-one
bash experiments/phase-one/run.sh desktop-linux --bootstrap-only
```

## Stock Home Assistant browser

With Node.js, npm and the pinned Playwright CLI Chromium available, run the same acceptance checks through the stock UI.

```sh
npx --yes --package @playwright/cli@0.1.25 playwright-cli install-browser chromium
bash experiments/phase-one/run.sh desktop-linux --browser
```

The runner publishes only the stock Core UI on an ephemeral host-loopback port. Core and the controller share a run-owned network namespace so the controller keeps its private loopback listener. Core gets a fresh configuration volume. The nested Docker socket remains dedicated to the controller and manager. The app stays on the nested, internal overlay. A temporary Playwright session uses a fresh lab owner account.

The browser drives the catalog, install, start, logs, restart, update, stop and uninstall. The Engine independently verifies the pinned digests, task generations, real overlay HTTP and quiescence. The controller is replaced with its state volume intact and a newer catalog snapshot. The runner checks that the task and generation survived, then restarts only lab Core to refresh its native update entity. The existing browser session reloads before installing the update.

See the [stock browser acceptance](evidence-browser.md) and [direct HTTP smoke evidence](evidence.md).
