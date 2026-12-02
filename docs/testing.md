# Test strategy and quality gates

Start each change with a red acceptance check at the same interface the caller uses. Keep tests diagnostic at each layer.

| Layer | Scope | Release evidence |
| --- | --- | --- |
| Unit and schema | Manifest and legacy app names, semver/architecture, required options and secret redaction, path normalization, route authorization and admission errors | Valid official examples and denied repositories, manifests, paths and capabilities. |
| Contract | Pinned aiohasupervisor calls, Core startup and repair status, native WebSocket routes, error envelopes, jobs/events, options, ingress sessions and app auth | Snapshots against the pinned upstream release and explicit regression checks when any version changes. |
| Integration | Stopped and running services, idempotency, partial failures, duplicate events, desired/observed state, restart and logs across tasks | Isolated Swarm service inspection and action traces. Replay from interrupted create/update/remove with unique identities. |
| End to end | Browser lifecycle, auth and ingress, Linux LAN discovery, MQTT, controlled migration, CephFS and fencing | Paired browser, manager, task and endpoint evidence. Physical/LAN tests require disposable Linux nodes and lab hardware. |
| Security and supply chain | Secrets scan, dependency and SBOM vulnerability scan, OCI index and platform images, signature/provenance, cross-app isolation, untrusted manifest/path rejection | Scan results and approvals tied to immutable digests. Run both supported platforms. |
| Recovery and release | Quorum loss, asymmetric partition, storage/radio fencing, backup and rollback, stale-owner recovery | Previous owner demonstrably loses side effects before reassignment. Restore an isolated backup and compare data integrity. |

Use the CI workflow for static and fixture checks and the runnable experiments for the lab. Online image scanning can run manually in CI. Before any release turn that scan into a required gate with reviewed, time-bounded exceptions and provenance verification. The basic bridge and Swarm fixtures use the Python and Ruby standard libraries. The lifecycle and ingress integration fixtures use the aiohttp version bundled with the pinned Core image. The Linux LAN fixture pins its Python dependencies. Reproduction tools such as Ruff, browser automation and container base images are separate dependencies.

## Local image scan snapshot

Trivy 0.77.0 examined the pinned Linux arm64 and amd64 images with the vulnerability database downloaded during the December 1 lab run. Counts are distinct vulnerability ID, package, severity and fix combinations reported by the scanner.

| Image | arm64 Critical | arm64 High | amd64 Critical | amd64 High |
| --- | ---: | ---: | ---: | ---: |
| Core 2026.11.3 | 5 | 73 | 5 | 73 |
| Mosquitto 7.1.3 | 10 | 169 | 10 | 169 |
| File editor 6.3.1 | 0 | 56 | 0 | 56 |

The severity gate returned findings for all three images. Review advisory, affected build, reachability and remediated digests before approving a deployment. These counts are a snapshot of the lab pins. Dependency and provenance approval remains open.
