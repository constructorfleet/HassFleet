# Engineering backlog

This Git-tracked issue register is the local issue tracker. Keep issue IDs stable when migrating to a hosted tracker.

| Issue | Phase | Workstream | Acceptance |
|---|---:|---|---|
| HF-01 | 0 | Upstream compatibility | Pin Core, frontend, Supervisor, apps, client dependencies and Kubernetes fork. Trace routes, trust and runtime contracts with owning source. |
| HF-02 | 0 | Runtime and Swarm | Exercise the pinned Mosquitto app with an explicit manifest-to-service translation and preserve app data through a clean cross-node migration. |
| HF-03 | 0 | Security and ingress | Verify native HA authentication, ingress HTTP and WebSocket handling, app isolation and downward API denials with compatible apps. |
| HF-04 | 0 | Networking and storage | Verify LAN discovery alongside private app traffic on Linux. Verify lost-owner and asymmetric partition behavior, then recover only after fencing. |
| HF-05 | 0 | Validation | Capture pinned artifacts, test commands, expected results and sanitized observations for every gate row. |
| HF-06 | 0 | Architecture decision | Compare four routes, record the gate decision and stop production work pending evidence and approval. |
| HF-11 | 1 | Catalog | Fetch existing app repositories, validate schemas and provenance, resolve architecture and digest, report unsupported capabilities and require approval for unsafe manifests. |
| HF-12 | 1 | Runtime and reconciliation | Implement install, update, remove, configure, start, stop, restart, status and logs through idempotent Swarm actions. Demonstrate retries, controller restarts and interrupted requests. |
| HF-13 | 1 | UI integration | Wire approved API and UI route. Verify native store behavior and graceful, truthful capability reporting with contract fixtures. |
| HF-21 | 2 | Workload contract | Handle options.json, folder mappings, bashio, Supervisor API, per-app token policy, DNS and discovery. Pin compatibility profiles and representative fixtures. |
| HF-22 | 2 | Ingress and backups | Verify HA-authorized HTTP/WebSocket proxy, identity and session boundaries, and the app backup contract. |
| HF-31 | 3 | Storage and ownership | Verify CephFS and a pluggable backend, UID/GID, backup consistency, fenced single-writer recovery, updates and rollback with failure injection. |
| HF-32 | 3 | Network and recovery | Verify host and overlay profiles, health checks, stopped-task reconciliation, node loss and recovery. |
| HF-41 | 4 | Hardware and migration | Add optional endpoint registry for native serial TCP, test external OTBR and ESPHome Bluetooth proxy, and build and rehearse Supervised backup migration and reversal. |
| HF-42 | 4 | Release | Publish compatibility documentation, gated release workflow, SBOMs, image signing/verification and upgrade testing. |

Phases 1–4 remain gated by HF-06 and owner approval. Each phase requires green checks for touched contracts and an explicit acceptance review.
