# HassFleet

HassFleet is the working name for a feasibility project to run Home Assistant Core and compatible Home Assistant apps as Docker Swarm services while preserving the native app experience where the contracts allow it.

[Phase 0 report](docs/phase-0.md) · [Decision record](docs/adr/0001-supervisor-compatibility-gate.md) · [Engineering backlog](ISSUES.md)

Phase 1 lab development has owner approval and a [constrained controller profile](docs/phase-1.md). The [production admission decision](docs/evidence/image-admission.md) remains open. The isolated Phase 0 experiments cover the [stock app store](experiments/store/README.md), [native Mosquitto lifecycle in Swarm](experiments/lifecycle/README.md), [clean migration on NFS in the Linux lab](experiments/linux-storage/README.md), [File editor and WebSocket ingress across nodes](experiments/ingress-swarm/README.md), and [Linux LAN discovery and fencing](experiments/linux-lan/README.md). The [Proxmox lab record](docs/evidence/proxmox-lab.md) describes the assigned guests.

HassFleet is an independent feasibility project. Home Assistant OS is the supported deployment with Supervisor and apps. [Home Assistant installation types](https://contributors.home-assistant.io/os/installation-types/).
