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
| HF-23 | 2 | EMQX compatibility profile | Qualify the pinned Community EMQX app manifest, options and environment translation, persistent `/data/emqx` mapping, MQTT listeners from HA and LAN, authenticated dashboard ingress and restart persistence on disposable Swarm. Keep host networking, system Erlang ports and image admission as explicit gates. |
| HF-22 | 2 | Ingress and backups | Verify HA-authorized HTTP/WebSocket proxy, identity and session boundaries, and the app backup contract. |
| HF-24 | 2 | EMQX dashboard ingress | Verify stock Core owner sessions, the pinned EMQX dashboard login and Overview, and access revocation against a real HassFleet-managed EMQX task on isolated Swarm. |
| HF-25 | 2 | EMQX MQTT over WebSockets | Verify the stock listener through a fixed MQTT relay, authenticated QoS 1 traffic and retained-message recovery after a stopped handoff. |
| HF-26 | 2 | EMQX image admission | Verify the released app bytes and publisher provenance, scan both platforms and record an explicit deploy decision. |
| HF-27 | 2 | Matter Hub LAN pilot | Import the pinned third-party catalog and verify IPv6 discovery, commissioning, synthetic entity control and fabric persistence through a task replacement in the disposable Linux lab. |
| HF-31 | 3 | Storage and ownership | Verify CephFS and a pluggable backend, UID/GID, backup consistency, fenced single-writer recovery, updates and rollback with failure injection. |
| HF-32 | 3 | Network and recovery | Verify host and overlay profiles, health checks, stopped-task reconciliation, node loss and recovery. |
| HF-41 | 4 | Hardware and migration | Add optional endpoint registry for native serial TCP, test external OTBR and ESPHome Bluetooth proxy, and build and rehearse Supervised backup migration and reversal. |
| HF-42 | 4 | Release | Publish compatibility documentation, gated release workflow, SBOMs, image signing/verification and upgrade testing. |

## Phase 0 status

- HF-01 has a pinned source trace and catalog proof. Convert the relevant routes into differential contract tests under HF-05.
- HF-02 has a working manifest-to-service experiment with clean migration and a separate [stock browser lifecycle run](experiments/lifecycle/evidence.txt). The [Linux guest runs](experiments/linux-lifecycle/README.md) verified the full lifecycle through stock Core APIs and separately through stock Chromium running in the Core guest. [Linux NFS migration](experiments/linux-storage/README.md) verified retained MQTT data after a clean cross-guest move.
- HF-03 has scoped HTTP and synthetic WebSocket ingress across nested nodes, Core role resolution over its reverse socket, and app API denials. The [Linux ingress run](experiments/linux-ingress/evidence-linux.md) repeated scoped HTTP and WebSockets across the two guests. The [credential probe](experiments/credential-lifecycle/evidence.md) verified TCP bearer rotation and revocation, two allowlisted assets, and ingress expiry and revocation for subsequent requests. Full File editor HTML admission, relay readdressing and revoking an open WebSocket remain open.
- HF-04 verified IPv4 discovery and independent Proxmox power fencing of a synthetic effect in the [VLAN 14 lab](experiments/linux-lan/evidence-native.md). The [IPv6 run](experiments/linux-lan/evidence-ipv6.md) confirmed link-local multicast and stock Core diagnostics. Routed IPv6, Matter/Thread, and CephFS and physical-radio fencing remain open.
- HF-05 has local quality checks, runtime transcripts and a [digest-specific admission review](docs/evidence/image-admission.md). The verified publishers and platform subjects establish provenance. Unresolved scans and the File editor credential concern still block admission.
- HF-06 records the [owner’s GO for Phase 1 lab development](docs/adr/0002-open-phase-one-development.md). Production admission remains separate.

## Phase 1 status

- HF-11 has a read-only native catalog, atomic snapshot validation and explicit HTTPS fetch of pinned revisions. App signature and runtime review inform operator-controlled digest admission.
- HF-12 has durable intent and a fixed-placement Swarm adapter. The [Phase 1 controller report](docs/phase-1.md) describes recovery checks and limits.
- HF-13 passes for the Phase 1 lab profile. The [stock browser run](experiments/phase-one/evidence-browser.md) recorded the complete lifecycle and matched each action to Swarm state. Additional app profiles are tracked under HF-21.

Phase 1 has acceptance evidence for the constrained lab profile. Subsequent phases and production deployment need their own evidence and approval. Each phase requires green checks for touched contracts and an explicit acceptance review.

## Phase 2 EMQX status

HF-23 has passed the fixed-placement EMQX controller lab, a separately monitored clean two-node MQTT handoff, and stock Core dashboard ingress through a lab relay. Production network, storage and image admission remain open. [EMQX profile and evidence](docs/phase-2/emqx.md).

HF-24 passes the isolated Swarm ingress profile for stock Core. Chromium used the native app-page Open Web UI control and the EMQX sidebar shortcut, both with fresh Core sessions and the dashboard rendered in the Home Assistant iframe. The run also verified removal of the shortcut after a reload, SCRAM login, protected Overview reads and active-user revocation. [Controller ingress evidence](experiments/phase-one/evidence-controller-ingress.md).

HF-25 passes for MQTT over WebSockets through the isolated broker relay. Authentication, retained QoS 1 traffic, TCP interoperability and clean task handoff passed. [WebSocket evidence](experiments/emqx/websocket-evidence.md).

HF-26 is closed as a production **NO-GO** for EMQX Community app 0.10.1. The exact published images contain withdrawn trust roots, and image and environment admission gates remain open for a replacement. [Production admission decision](docs/evidence/emqx-admission.md).

HF-27 passed the isolated Matter Hub LAN pilot. HassFleet parsed all three channels from the pinned RiDDiX repository. The lab commissioned the stock Hub over IPv6 and confirmed Core state before and after a clean same-node replacement using the original fabric. The 2.1.0 image and its broader runtime contract remain blocked for production. [Pilot report and reproduction](docs/phase-2/matter-hub.md).
