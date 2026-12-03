# EMQX MQTT over WebSocket acceptance

The 2026-12-03 UTC run exited zero on the local Docker Desktop ARM64 host with two disposable nested Docker Engine 29.0.4 nodes. It used the same pinned Community EMQX app 0.10.1 and disposable storage as the [TCP and storage run](evidence-mqtt.md). The app ran its stock MQTT over WebSocket listener on port 8083 and path `/mqtt`. The client used Paho MQTT 2.1.0 over MQTT 5. The runner verifies the pinned wheel SHA-256 before staging it for offline import. [EMQX WebSocket listener](https://docs.emqx.com/en/emqx/latest/develop/connect-emqx/mqtt-over-websocket.html) · [Paho release](https://pypi.org/project/paho-mqtt/2.1.0/).

```sh
bash experiments/emqx/run.sh desktop-linux --websocket
```

The opt-in run forwards 8083 through the MQTT-only relay as well as the existing TCP port 1883. The broker task only joins the private app overlay. The client uses the separate synthetic LAN overlay. The two services publish no host ports. The WebSocket probe tests broker authentication independently of the HTTP upgrade.

| Assertion | Observation |
| --- | --- |
| Test sensitivity | The pinned broker was running during the red run. Its stock WebSocket listener announced 8083, but the TCP-only relay returned connection refused on that port. |
| Listener scope | EMQX returned HTTP 404 for a WebSocket upgrade on a path outside `/mqtt`. From the synthetic LAN, the relay's dashboard port 18083 and WSS port 8084 rejected direct TCP connections. The broker service name was unreachable directly. |
| Broker authentication | The WebSocket transport reached MQTT, and EMQX returned an MQTT authentication denial for missing and incorrect credentials. The provisioned non-superuser credential connected. |
| Message delivery | The broker acknowledged a retained QoS 1 publish sent over WebSocket. A separate WebSocket client and a TCP client each received the exact retained topic and payload at QoS 1. |
| Handoff | The manager remained reachable while the source task stopped. The same service moved to the worker and repeated the credential denials and retained reads over both transports. |
| Cleanup | The harness removed its labeled engines, volume and network. The outer Docker engine stayed outside Swarm mode. |

A runtime profile only needs an explicit, network-scoped relay to the broker's MQTT WebSocket listener. Keep the Dashboard ingress on its existing management path. A client-facing deployment outside this private lab would need an operator-approved WSS endpoint and its own network and certificate policy. TLS, physical LAN routing, and partition failover were outside this run.
