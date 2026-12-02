# Phase 1 controller and nested Swarm smoke

The first complete run used controller source from integration commit `55307ee` and the smoke harness at `8fc06c8`. Docker Desktop Engine 29.9.3 ran on Linux arm64, with a disposable Engine 29.0.4 nested manager. The test used both [pinned whoami OCI indexes](README.md). The controller received the integrated project's lockfile dependencies and a synthetic local catalog.

From a checkout containing the integrated controller and harness, reproduce with:

```sh
python3 -m unittest discover -s experiments/phase-one
shellcheck experiments/phase-one/run.sh
ruff format --check experiments/phase-one
ruff check experiments/phase-one
bash experiments/phase-one/run.sh desktop-linux
```

A repeat at integrated commit `013c110` also exited zero. Both runs recorded these observations.

```text
PASS isolated single-node Docker Swarm over its private Unix socket
PASS native-shaped store with denied unauthenticated and mismatched bearer writes
PASS stopped install, pinned digest and no published ports, mounts, or elevated capabilities
PASS start, verified nested task, private-overlay HTTP and native-shaped logs
PASS restart replaced the running task
PASS cold controller replacement recovered the existing app task and persisted installed version
PASS update moved the running service to the second admitted image digest
PASS stop and remove with the catalog entry retained and the outer engine unchanged
```

The restart and update both incremented the independent Engine generation. Cold controller replacement retained both the previous task and generation. The stop assertion inspected actual running containers as well as zero desired replicas. The runner completed its labeled cleanup. The outer Desktop engine remained outside Swarm mode.

This test exercises raw Core-facing HTTP and real nested Swarm behavior. Stock Core client coverage, real repository fetching and production image admission have separate evidence requirements.
