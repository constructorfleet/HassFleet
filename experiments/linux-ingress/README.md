# Native ingress with host-networked Core on Linux

Repeat the [nested Swarm ingress experiment](../ingress-swarm/README.md) on the assigned two disposable Linux guests. The manager runs a stock Core Swarm task on its host network and a trusted gateway container on a dedicated Docker bridge. The worker runs the stock File editor image and the private echo fixture as Swarm services. Both apps use separate private overlays. No app service publishes a host port or receives an Engine socket or device.

The amd64 Debian two-guest run passed. See the [sanitized assertions and cleanup results](evidence-linux.md).

Core uses `127.0.0.1:18083` for the gateway. The gateway is published only on manager loopback, and its dedicated bridge uses the ingress fixture's existing `10.71.0.0/24` control address range. The app overlays use `10.72.0.0/24` and `10.73.0.0/24`. Core and gateway share the manager-local Supervisor Unix socket through a scratch mount. Stock Core listens on `127.0.0.1:80` and loads the frontend with its required integrations. Discovery stays with the dedicated LAN experiment. The HA user-authentication checks run inside Core. [Docker loopback publishing](https://docs.docker.com/engine/network/port-publishing/) · [Swarm host networking](https://docs.docker.com/engine/network/drivers/host/) · [Swarm overlay networks](https://docs.docker.com/engine/swarm/networking/).

## Run

Use Bash, Docker Engine 28 or newer, OpenSSL, iproute2, curl and timeout on an already configured two-guest Swarm. Stage this repository's `experiments/` tree on the two assigned guests, preserving the `store/` and `ingress-swarm/` sibling fixtures. Use an eight-hex-digit run ID and the signed-off short hostnames and IPv4 addresses. Confirm ports 80 and 18083 are available on the manager and that no other lab is using the fixture subnets before setup.

Run the manager commands locally on the assigned manager.

```sh
bash experiments/linux-ingress/guest.sh preflight manager "$RUN_ID" "$MANAGER_NAME" "$MANAGER_IP" "$WORKER_NAME" "$WORKER_IP"
bash experiments/linux-ingress/guest.sh setup manager "$RUN_ID" "$MANAGER_NAME" "$MANAGER_IP" "$WORKER_NAME" "$WORKER_IP"
```

The setup runs the real File editor and echo acceptance suite. It tests stock ACL denial, exact-gateway address admission, scoped tokens, stock Core's owner and standard-user roles, File editor HTML, absent/invalid/cross-role cookie denial, and authenticated WebSocket text and binary forwarding. Failed setup attempts clean up the owned resources. Successful setup leaves the services active for the worker check.

While the manager services are active, run the worker commands locally on the assigned worker.

```sh
bash experiments/linux-ingress/guest.sh preflight worker "$RUN_ID" "$WORKER_NAME" "$WORKER_IP" "$MANAGER_NAME" "$MANAGER_IP"
bash experiments/linux-ingress/guest.sh worker-check worker "$RUN_ID" "$WORKER_NAME" "$WORKER_IP" "$MANAGER_NAME" "$MANAGER_IP"
```

The worker verifies connectivity to the assigned manager's Swarm port, denial on its LAN gateway port, and HTTP 420 from File editor when a different peer on the private app overlay connects directly.

Clean up on the manager.

```sh
bash experiments/linux-ingress/guest.sh cleanup manager "$RUN_ID" "$MANAGER_NAME" "$MANAGER_IP" "$WORKER_NAME" "$WORKER_IP"
```

Cleanup scopes Engine operations by the unique experiment label and verifies scratch ownership. It leaves the Swarm and guest configuration in place. Keep the sanitized PASS output and avoid printing generated credentials or raw logs.

This experiment covers File editor's HTML entry point and the separate echo fixture. The host-networked Core profile uses the manager's native namespace. LAN mDNS/SSDP and IPv6 remain the [discovery experiment's](../linux-lan/README.md) responsibility. Automatic relay readdressing and app asset streaming are outside the ingress fixture.

## Local checks

```sh
bash experiments/linux-ingress/test.sh
shellcheck experiments/linux-ingress/*.sh
```
