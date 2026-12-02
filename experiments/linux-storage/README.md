# Mosquitto data after a clean Linux Swarm handoff

This experiment moves the official Mosquitto app, pinned to the manifest and image used by the lifecycle probe, from the Core VM's local scratch directory to a worker mounting that same directory over NFSv4.2. The pass condition is a different Swarm task on a different Linux guest reading the retained value written through MQTT before the original task stopped.

The script constrains the broker to one named node throughout, scales it to zero, observes the old task terminated on the reachable Engine, and checks both Engines for running broker containers before permitting the new placement. It aligns scratch-file ownership with the NFS anonymous UID while the app is stopped. A clean handoff shows that data can follow an app with compatible writable storage. The lost-node and partition experiments assess fencing separately.

## Reproduce on the authorized disposable guests

1. Provide a working SSH config for `hassfleet-phase0-core` and `hassfleet-phase0-worker`. The launcher checks both hostnames, both IPv4 addresses, both Swarm node IDs, established roles, readiness, and cluster size before creating anything. The worker must stay connected for the entire run.
2. Provide `nfs-kernel-server` on Core and `nfs-common` on the worker. The guest package commands used in this lab were `sudo apt-get -y --no-install-recommends install nfs-kernel-server` and `sudo apt-get -y --no-install-recommends install nfs-common` respectively. The experiment expects zero existing exports and ownership of the NFS service window.
3. Pull the pinned Mosquitto image on both nodes and the pinned Python API fixture image on Core, using the OCI references at the top of `run.sh`. The test runs through the Debian Linux Engines, separate from Docker Desktop.
4. From the repository root, run `(cd experiments/linux-storage && PYTHONDONTWRITEBYTECODE=1 python3 -m unittest -v test_verify)`, then `bash experiments/linux-storage/run.sh /absolute/path/to/lab/ssh-config`. The launcher uses Bash, OpenSSH, OpenSSL, Ruby with YAML and JSON, Python 3 and shasum on the invoking host.
5. Preserve the `NFS PASS`, `MQTT PASS`, `SWARM PASS` and `CLEANUP PASS` lines. Confirm that the old and new tasks are distinct, and that the second read does not run any MQTT publish. Compare with the [recorded live run](evidence.md).

The NFS export admits only the worker VM address with reserved-port AUTH_SYS and UID/GID squashing. The worker mounts with `nosuid,nodev,noexec`, the broker publishes no host port, and its app-facing `supervisor` alias is local to this test's overlay. Use synthetic credentials and state only. IP-filtered AUTH_SYS is a lab transport, with production storage authorization and fencing still gated. The scope is one broker and one disposable API fixture. Shared CephFS, outage recovery, backup/restore formats, and durability after forced termination require separate evidence.
