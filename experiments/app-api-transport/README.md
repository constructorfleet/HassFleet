# App API transport in pinned images

This probe runs the embedded Bashio library and curl in official Mosquitto 7.1.3 and File editor 6.3.1 images. It calls the app options endpoint through two lab listeners. Each image gets a readable Unix socket in a disposable volume. The socket check uses Docker's none network. The TCP check uses a separate internal bridge and a random bearer. The harness publishes no host ports and gives no container a Docker socket.

```sh
bash experiments/app-api-transport/test.sh
```

The positive Unix control uses each image's own curl. It shows that the mounted socket works with that binary. Bashio gets the same mount and `SUPERVISOR_SOCKET`, yet attempts the default HTTP endpoint. With authenticated TCP, the same Bashio function reads the fixture response. This exercise calls the real API helper without running each image's normal init. Earlier Swarm experiments ran the normal entrypoints with a bounded TCP API. [Pinned images](../../docs/versions.md) · [Linux lifecycle](../linux-lifecycle/evidence.md) · [Linux ingress](../linux-ingress/evidence-linux.md).

Both published images require the legacy TCP path for this Bashio call at the tested digests. Current upstream Supervisor can mount a dedicated client socket and omits the legacy bearer if TCP support is disabled for the app. An app with a socket-aware client has a separate transport profile. App-side socket ownership across Swarm nodes and official Supervisor identity equivalence remain qualification checks. [Pinned socket injection](https://github.com/home-assistant/supervisor/blob/8ee64eb99ba042c58a0321e11d3af9f88bce7599/supervisor/docker/app.py#L225-L249) · [Pinned socket and bearer rules](https://github.com/home-assistant/supervisor/blob/8ee64eb99ba042c58a0321e11d3af9f88bce7599/supervisor/api/middleware/security.py#L347-L389).
