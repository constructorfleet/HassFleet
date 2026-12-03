# Phase 1 controller

The owner approved lab development under [ADR 0002](adr/0002-open-phase-one-development.md). This prototype retains the stock Core store and app-control interface. It reconciles one digest-admitted Swarm service per app on the configured node and stores desired state in SQLite.

## Run

Use Python 3.12 or later on the controller host. Install from the lock and provide an operator-owned JSON configuration.

```sh
uv sync --locked
uv run --locked python -m hassfleet --config /path/to/controller.json
```

Use one state database and controller process for each Swarm namespace. The trusted lab controller uses a dedicated Engine Unix socket. A controller process compromise would grant authority over that lab manager. App task specs omit the socket and published ports. Provide an internal overlay and a single explicit node. A manager rejected by cluster, ownership or placement checks causes an error and leaves the desired operation available for retry.

| Field | Purpose |
| --- | --- |
| `state` | SQLite file in an existing private directory. A process lock protects this database. |
| `core_token_file` | Regular owner-only file with a single generated bearer of 32 to 1024 printable ASCII characters. |
| `arch` | `amd64` or `aarch64` for release admission. |
| `listen.host`, `listen.port` | Loopback or an explicit private unicast IPv4 address and TCP port. Point the stock Core `SUPERVISOR` setting here and give Core the same bearer as `SUPERVISOR_TOKEN`. |
| `repositories` | Array of `id`, `url`, pinned Git `revision`, local snapshot `root` and an optional display `name`. |
| `admissions` | Object of catalog slug to version to approved image reference. Use the manifest's registry and image repository followed by an exact `@sha256:…` digest. |
| `swarm` | `socket_path`, `cluster_id`, `node_id`, `namespace` and private `network_id`. |
| `core_version` | Optional Core version reported for the tested handshake. Defaults to `2026.11.3`. |

Relative file paths are interpreted relative to the configuration file. The native store displays catalog entries and admission limitations. The owner controls repository changes through the local configuration and existing snapshots. Run `uv run --locked python -m hassfleet --config /path/to/controller.json --fetch` to fetch pinned HTTPS Git snapshots before starting the controller.

Install creates a stopped service. Start and stop change desired state. Restart advances the rollout generation. Update selects the current catalog release after checking its admission. Uninstall retains an outstanding intent until the owning task is confirmed stopped and the service is removed. A retry after an interrupted Engine operation replays the same desired generation. For a revoked admission, the controller attempts to stop an existing owned service and leaves reinstatement under operator control.

The controller exposes bounded log snapshots and reports observed runtime state separately from desired state. The supported app profile uses a published image with an empty runtime options schema. App options delivery, ingress, persistent mappings and automatic failover remain staged. The controller uses plain HTTP on a dedicated private path to Core. Shared network exposure and production manager brokering remain outside this profile. The current build applies one controller instance to one explicit node. Review image-defined behavior, including declared volumes, when setting admission. The synthetic lab app provides a reproducible check of the Phase 1 profile.

## Acceptance

```sh
uv run --locked python -m unittest discover -s tests
```

The [disposable smoke experiment](../experiments/phase-one/) specifies the synthetic image, manager scope and cleanup. Python dependencies are locked. The production decision remains independent of the Phase 1 lab result. [Image admission](evidence/image-admission.md).

## December 2 validation

| Layer | Check | Result |
| --- | --- | --- |
| Static and contract | 49 controller tests and 7 smoke-harness tests. Ruff format and lint, ShellCheck, workflow lint, lock resolution and Gitleaks. | Passed locally. |
| Upstream catalog | Parsed 25 entries from the pinned official app store snapshot and fetched the pinned File editor repository over HTTPS by exact Git commit. | Passed for metadata. Admission reports File editor's runtime capabilities as unavailable. |
| Native Core | Unmodified Core `2026.11.3` completed stock owner OAuth and requested the store and installed app details via the native WebSocket. The fixed `aiohasupervisor 0.8.1` client separately verified typed startup and catalog responses. | Passed against the Phase 1 HTTP adapter with a synthetic controller. |
| Swarm adapter | Docker Engine `29.0.4` on two disposable arm64 nodes installed at zero replicas, placed the task on the specified worker, read logs, restarted and removed it after quiescence. It refused changes while the worker was paused. | Passed with real Engine calls. |
| Integrated controller | Catalog and bearer denials, install, actual task HTTP and logs, restart, state recovery after controller replacement, digest update, stop and uninstall. | Passed in the [disposable nested Swarm](../experiments/phase-one/evidence.md). |
| Stock browser and controller | Stock owner onboarding and the full Apps UI lifecycle with independent Engine observations, including controller replacement and native update. | Passed for the [fixed-placement synthetic profile](../experiments/phase-one/evidence-browser.md). |
| Dependencies | `pip-audit 2.10.1` checked the exported runtime lock. | No known vulnerabilities reported on the check date. |
| Lab fixture images | Trivy `0.77.0` scanned the two whoami digests for High and Critical findings on arm64 and amd64. | v1.10.4 reported 1 Critical and 25 High per architecture. v1.11.0 reported 1 Critical and 26 High per architecture. Isolated fixtures only. |

HF-13 passes for the Phase 1 lab profile. The next acceptance profile needs an intended app and Phase 2 approval. Production deployment remains subject to the separate admission decision. The [initial hosted Phase 1 checks](https://github.com/constructorfleet/HassFleet/actions/runs/46920540089) passed at `ea41eb4`.
