# EMQX disposable acceptance

This harness is being developed for HF-23. It must use a dedicated nested Docker Engine, private Swarm overlay, fresh local test volume, synthetic MQTT clients and loopback-only browser ingress. It must refuse an active outer Swarm, nonlocal Docker endpoint, unrecognized Engine, and any object without the current run label.

No runnable EMQX workload is admitted yet. Before enabling the live portion, pin release `v0.10.1` source and discover the published app image and platform digests from the release metadata. Verify the image entrypoint, image-declared volumes, app-specific storage paths, environment handling and first-run credentials. Keep real radios and production broker clients outside this test.

Planned observable results:

- Native manifest view marks EMQX unavailable until the options, mapping, network and ingress profile is admitted.
- Valid `EMQX_` options reach only that app. Invalid names, duplicate keys, unsafe paths and arbitrary privileges fail before service creation.
- MQTT pub/sub succeeds from a test client on the allowed overlay. Other workloads and an external synthetic LAN client follow explicit allowlisted network policies.
- Dashboard is usable through an authenticated app ingress session with HTTP and WebSocket support. Direct backend access, another app identity, missing bearer and expired session are denied.
- A retained MQTT message and dashboard authentication survive a clean app replacement using the same persistent directory.
- App tasks receive no manager socket, host networking, broad capabilities or undeclared mounts. Cleanup verifies each run-owned object against the captured Engine identity and label.
