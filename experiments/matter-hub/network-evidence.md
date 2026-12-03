# Matter Hub IPv6 commissioning and restart

Run the deployment and commissioner against the same fresh eight-hex-digit lab ID. Wait for `READY` from the deployment in terminal one before starting the second terminal. The launcher requires the local, inactive Docker Desktop engine and creates its own disposable Linux Swarm.

```sh
# Terminal one
bash experiments/matter-hub/run.sh desktop-linux RUN_ID --commission

# Terminal two
bash experiments/matter-hub/network-run.sh desktop-linux RUN_ID
```

The app was RiDDiX Home Assistant Matter Hub 2.1.0, pinned to `sha256:b274b3258cc9ba84def87751fce405830b94c1025e7c3b1672d011785a81ffca`, with stock Home Assistant Core 2026.11.3. The commissioner ran Matter.js 0.16.11 using the npm lockfile and Node.js 22.22.0 pinned to the OCI index `sha256:dd9d21971ec4395903fa6143c2b9267d048ae01ca6d3ea96f16cb30df6187d94`. [Hub release](https://github.com/RiDDiX/home-assistant-matter-hub/releases/tag/v2.1.0) · [Matter.js commissioning controller](https://github.com/matter-js/matter.js/blob/v0.16.11/packages/matter.js/src/CommissioningController.ts)

The Core and Hub tasks shared the isolated Swarm manager's host network. The commissioner was a separate process on the worker's network namespace. The two Engine namespaces were connected only to one internal IPv6-capable Docker bridge during the test. Core listened on its manager loopback. The commissioner had the one disposable Matter pairing file during initial commissioning and did not receive a Home Assistant token. Matter used one synthetic Home Assistant switch and UDP port 5540 on the lab link.

- The commissioner queried mDNS on its private `eth0` with IPv4 disabled, selected the sole commissionable bridge advertising the expected IPv6 ULA, and added it to a fresh Matter fabric. The acceptance runner requires a secure Matter session, one bridged OnOff endpoint, and remote attribute reads.
- A Matter turn-on changed the initially off OnOff attribute. An independent read on stock Core observed the same synthetic switch turn on.
- The deployment scaled the pinned Hub service to zero and observed the old task exit on the reachable manager before starting its replacement on the same node with the original `/config`. A fresh commissioner process mounted its retained fabric state without the pairing file. It forced a new operational mDNS lookup for the original fabric and node, established a secure session, read the retained on state, and issued turn-off. A separate Core read confirmed the switch was off.

Clean run `c8af61e2` returned exit 0 from both runners on ARM64 Linux. It ran the committed deployment `85ccc25` and commissioner `a12dd98`.

```text
PASS IPv6 mDNS discovered the isolated Matter Hub on UDP 5540
PASS Matter commissioner added the bridge to its lab fabric
PASS Matter OnOff read and turn-on succeeded on the commissioned endpoint
PASS stock Home Assistant confirms the Matter turn-on changed the synthetic switch
PASS IPv6 mDNS rediscovered the same operational Matter identity after restart
PASS retained fabric reconnected after restart and changed the same endpoint to off
PASS stock Home Assistant confirms the post-restart Matter turn-off changed the same switch
```

The deployment runner recorded the replacement and teardown checkpoints.

```text
PASS old Hub task confirmed stopped on reachable source before replacement
PASS replacement task uses the same pinned node and existing /config
PASS removed Matter Hub service and waited for its task to exit
PASS removed only run-owned engines, networks and scratch volumes
```

Independent listings found zero containers, networks or volumes with the run label. The outer Docker Desktop engine remained in inactive Swarm mode.

This run uses fixed placement, same-node storage, and a single isolated Linux L2. Routed traffic, physical smart-home devices, Thread or Wi-Fi onboarding, platform certification, and relocation or fencing after node loss remain outside the observed result.
