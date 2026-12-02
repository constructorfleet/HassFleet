---
status: accepted
---

# Prove the native contract before selecting a runtime implementation

Keep Phase 0 in disposable labs. Use a narrow independent Supervisor contract probe to isolate Core and frontend behavior, and a separate service experiment to isolate Swarm behavior. The decision to ship, select a production stack, or fork upstream stays open until the same pinned combination passes the [feasibility gate](../phase-0.md).

| Option | Evidence and trade-off |
| --- | --- |
| Fork current upstream Supervisor | Preserves the broadest catalog, app policy, ingress and REST contracts. Upstream starts HAOS, local Docker, OS and plugin management as part of the same process. A backend seam must cover task placement, host services, events and storage, and releases would carry a recurring rebase and security burden. |
| Extend the Kubernetes fork | Confirms that the runtime can be separated in practice. Several paths remain Kubernetes-specific. Its delta is 732 upstream-only commits away from the reviewed release and predates current ingress and socket identity controls. Reuse the seam ideas and audit tests independently before considering code reuse under Apache-2.0. |
| Independent compatible API | A narrow external fixture already serves a stock native catalog. Useful for contract tests and possibly an admitted subset. Native lifecycle, jobs, callbacks, two-way identity, ingress and version drift remain a continuing maintenance obligation. |
| Custom UI with HA Container | A separately authenticated dashboard or integration can manage admitted Swarm apps with a smaller API and avoid same-origin app content. Gives up the native store, inline options/lifecycle and ingress parity. Only pursue with explicit approval if native feasibility fails. |

See the [source comparison](../evidence/runtime-reuse.md) and [threat model](../threat-model.md). Record a new ADR if the gate passes and the team selects a production route. The supported migration fallback when native apps matter most is Home Assistant OS, including in a VM. The supported Home Assistant route when separately managed workloads matter most is Home Assistant Container, with apps run as independent services. [Home Assistant migration guidance](https://www.home-assistant.io/blog/2025/05/22/deprecating-core-and-supervised-installation-methods-and-32-bit-systems/).
