# Clean Linux Swarm migration evidence

**December 2, 2026 Mountain Time.** Two disposable, distinct Debian Linux/amd64 guests running Docker Engine 29.9.3. Core hosted the temporary NFS server and the first Mosquitto task. The other guest mounted the export over NFSv4.2 and ran the replacement task. Both Swarm nodes remained reachable throughout the handoff.

The manifest fixture matched SHA-256 `6c01eca04baf9e2d817c27b9844117b8f869330db75f114e2642734a79de336a` from `home-assistant/apps@936fa57334ea784dc2aa75a0c02ac5a3e2136915`. Both guests used the same official Mosquitto 7.1.3 digest `sha256:f126117ec9499f6b872f746255d68a7b44398ac1181dae47cc5ef39d2ffefcc1`. The broker published zero host ports. The test used distinct app credentials, synthetic data and its own API and overlay.

```text
LAB hf-storage-f0f9efda5844 stock Mosquitto image and official manifest verified
NFS PASS NFSv4.2 mount with one authorized worker and squashed credentials
MQTT PASS retained message published and read with broker on hassfleet-phase0-core, task pj97kbrh4y2i
SWARM PASS both reachable Engines report no running broker task before handoff
MQTT PASS original retained message read without republishing on hassfleet-phase0-worker, task gj3dto9ryz3i
CLEANUP PASS workload, API, overlay, export, mount and scratch directories removed
```

The worker read the original MQTT retained message from the same scratch storage. The test aligned existing file ownership offline with the NFS anonymous UID, a deliberate accommodation in this lab profile. During an earlier attempt the Engine had already pruned the stopped task record when queried. The completed run established the stopped state through both live Engines and the manager's desired replica count, then checked that the new task and node IDs differed. This evidence covers a clean operator-directed migration. Node loss, production CephFS, automatic failover and hardware ownership require separate evidence.

The run exited zero. NFS prerequisite packages remained installed on the disposable guests, with the NFS server and rpcbind stopped.

Bash syntax, ShellCheck, Ruff lint and formatting, and the four verifier tests passed locally.
