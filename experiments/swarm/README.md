# Mosquitto on an isolated two-node Swarm

```sh
shellcheck experiments/swarm/{run,test}.sh
bash experiments/swarm/test.sh
python3 -m unittest discover -s experiments/swarm
bash experiments/swarm/run.sh desktop-linux
```

Requires local Docker Desktop for macOS with its user Unix socket, the CLI, Bash, curl, Ruby, Python 3 and OpenSSL. The script checks the context endpoint and Docker Desktop identity and allocates a unique bridge, volume and two nested daemons. Only the two disposable Docker-in-Docker nodes run privileged. Their API listens on a Unix socket inside each node. The app and API fixture are ordinary Swarm services without manager socket, published ports or device mounts. Cleanup removes labeled resources created by the run. The first run pulls pinned OCI images.

The script downloads the official manifest at a fixed commit, verifies the SHA256, reads the image version and default options, and applies the specific MQTT port and mappings to a stopped service. It configures a disposable local MQTT user. The app-facing fixture recognizes exactly two lab credentials and a few routes. It serves Mosquitto's options and acknowledges discovery and service registration, without forwarding to HA. The controller scenario starts the stock service on the manager, writes and reads a retained message over the private overlay, reads service logs, proves the stopped task on a reachable daemon, moves to the worker, checks the retained message and removes the service.

The two daemon containers share a Docker Desktop volume. Migration validates use of one persistent data directory across Swarm placement, with neither a CephFS mount nor independent host disks. The partition experiment disconnects the current worker's outer network while the old task runs, then verifies that pinned placement leaves the successor stopped. The script checks that the lab worker is shut down before a replacement starts. It models an operator-mediated fence for this nested lab. The production cluster needs an independent compute, storage and hardware fence with its own acceptance run.

See the [Phase 0 results](../../docs/phase-0.md) before relying on any capability.
