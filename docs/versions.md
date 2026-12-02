# Phase 0 baseline

Verified December 1, 2026. These pins reproduce observations and are subject to the gate's security acceptance. Track immutable revisions and both Docker platform descriptors for any later acceptance run.

| Component | Source or OCI index |
| --- | --- |
| Core 2026.11.3 | Source `92da9f154079459b9e547126f9bd9fce726de16a`, OCI `ghcr.io/home-assistant/home-assistant:2026.11.3@sha256:24e541ddae5818bf8eb27898b9ba00d0c344a655aa5097e9e9bd4b19356be847`. [Release](https://github.com/home-assistant/core/releases/tag/2026.11.3) |
| Frontend 20261028.8 | Bundled by this Core, source `1ea5f1ab4f487eee3e4042099d3bc8806e0c68fa`. [Core frontend pin](https://github.com/home-assistant/core/blob/92da9f154079459b9e547126f9bd9fce726de16a/homeassistant/components/frontend/manifest.json) |
| Core's Supervisor client | `aiohasupervisor==0.8.1`, source `aa4eec3403cb942b3acf1c87c41be1359bf02877`. [Core dependency pin](https://github.com/home-assistant/core/blob/92da9f154079459b9e547126f9bd9fce726de16a/homeassistant/components/hassio/manifest.json) |
| Supervisor 2026.12.0 | Reviewed source `8ee64eb99ba042c58a0321e11d3af9f88bce7599`. [Release](https://github.com/home-assistant/supervisor/releases/tag/2026.12.0) |
| Kubernetes fork | Reviewed source `90b6aa73eef9c0bd1ce10bf72e540e91ef0f3e5b`. [Pinned source](https://github.com/shantur/homeassistant-k8s-supervisor/tree/90b6aa73eef9c0bd1ce10bf72e540e91ef0f3e5b) |
| Official apps catalog | `936fa57334ea784dc2aa75a0c02ac5a3e2136915`. [Pinned catalog](https://github.com/home-assistant/apps/tree/936fa57334ea784dc2aa75a0c02ac5a3e2136915) |
| Mosquitto 7.1.3 | `ghcr.io/home-assistant/app-mosquitto:7.1.3@sha256:f126117ec9499f6b872f746255d68a7b44398ac1181dae47cc5ef39d2ffefcc1`. [Manifest](https://github.com/home-assistant/apps/blob/936fa57334ea784dc2aa75a0c02ac5a3e2136915/mosquitto/config.yaml) |
| File editor 6.3.1 | `ghcr.io/home-assistant/app-configurator:6.3.1@sha256:95003ec498bf6060e9bfcbd1ad71da67051fdd2088e163abceae687419702f95`. [Manifest](https://github.com/home-assistant/apps/blob/936fa57334ea784dc2aa75a0c02ac5a3e2136915/configurator/config.yaml) |
| Lab runtime | Docker Desktop 4.100.1, outer Engine 29.9.3, Linux arm64. Nested Swarm uses Docker Engine 29.0.4 from digest-pinned Docker-in-Docker. See [runtime harness](../experiments/swarm/run.sh). |
| Proxmox lab runtime | Debian 13 generic-cloud amd64 build `20261130-2678` on Proxmox VE 9.2.20. Docker Engine 29.9.3 on the two guests. [Provisioned lab](evidence/proxmox-lab.md) |

For an upgrade, resolve tags to release SHAs and multi-platform image indexes, diff Core's exact frontend and aiohasupervisor dependencies and Supervisor route, model and middleware changes, and record signatures or provenance where published. Enumerate platform manifests, then run the contract suite against the previous and proposed combination. Stage one upgrade dimension per run where possible, and require a rollback exercise using unchanged state or a compatible backup. Keep Linux arm64 and amd64 separate in evidence.
