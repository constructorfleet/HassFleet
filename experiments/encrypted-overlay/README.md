# Encrypted application overlay on VLAN 14

Run the probe from a workstation with verified SSH identities for the two disposable HassFleet Proxmox guests. The runner checks the exact guest names and Swarm node IDs before creating a temporary internal overlay and two lab services. The services have no published ports, elevated capabilities, host mounts or Docker socket. The non-attachable overlay keeps standalone containers out of this test network.

```sh
bash experiments/encrypted-overlay/test.sh
bash experiments/encrypted-overlay/run.sh "$LAB_SSH_CONFIG"
```

A manager-pinned server serves one synthetic marker. A worker-pinned job retrieves it over HTTP on the encrypted overlay and stays attached while the probe observes Linux XFRM packet counters for the configured peer addresses. Counter inspection uses `nokeys` and records only the count. Docker uses IPsec for data on overlays created with `--opt encrypted`. IP protocol 50 must work between the Swarm data path addresses. [Overlay encryption](https://docs.docker.com/engine/network/drivers/overlay/#encrypt-traffic-on-an-overlay-network) · [Swarm port and protocol requirements](https://docs.docker.com/engine/swarm/swarm-tutorial/#open-protocols-and-ports-between-the-hosts).

The December 2, 2026 run passed on both assigned Debian amd64 guests using Docker Engine 29.9.3. The assigned worker received the exact marker, manager-side Linux ESP counters for the peer pair advanced from 0 to 10 packets, and cleanup removed both services and the overlay. The workload was a separate synthetic check. The earlier Mosquitto and ingress gateway runs used their own overlays. [Lab identities](../../docs/evidence/proxmox-lab.md).
