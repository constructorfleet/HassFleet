# EMQX compatibility profile

HF-23 selects the Home Assistant Community EMQX app as the first Phase 2 workload. This profile starts with repository metadata pinned at source commit `e0d0d4f3c65d0212347b093724d1b8a036f5578c` (tag `v0.10.1`) and current source observations checked at `2fe826ecb01078e40c05983adc41ea3e7325754e`. The moving repository head is metadata context only. The release tag and app image digest must both be pinned before workload execution.

The app manifest declares `ingress: true`, streaming ingress, dashboard port `18083`, writable `ssl` and `addon_config` mappings, `host_network: true`, and options `env_vars` validated against `EMQX_` variable names. The current Phase 1 runtime admits an empty options schema and no mappings, ingress or host networking. Catalog inspection therefore rejects the release. This record does not approve deployment of the upstream image.

## Workload contract to implement

1. Validate EMQX options against the pinned manifest schema. Translate `env_vars` as a list of `{name, value}` pairs into the exact container environment. Reject duplicate names, names outside `EMQX_([A-Z0-9_])+`, invalid value types, null bytes, and oversized configuration. Never place values in logs, errors, command arguments or store metadata.
2. Map `addon_config` to an app-owned persistent directory and `ssl` to the operator-provisioned certificate directory. Resolve each path under an allowlisted root, set ownership and permissions, and refuse symlinks or path escape. Keep the node name stable across restart. The data path required by the pinned app entrypoint is `/data/emqx`.
3. Give the workload only app-scoped overlay connectivity. Do not reproduce `host_network` as a manifest default. Publish explicit MQTT listener ports only through an operator-selected network profile. Decide separately how physical LAN MQTT clients reach the broker while preserving mDNS/SSDP discovery.
4. Implement ingress for the dashboard with per-app identity and authenticated HTTP/WebSocket proxying. Never publish port `18083` directly. Keep the app's own dashboard authentication enabled. The app's documented default `admin/public` password requires a tested first-run rotation path before considering a reachable dashboard acceptable.
5. Verify restart and replacement preserve `/data/emqx`, options, dashboard users, authentication records and retained MQTT messages. A stopped or partitioned task must be confirmed quiescent before storage ownership changes.
6. Review image provenance, license and both platform vulnerability scans by immutable digest. Community documentation identifies EMQX 6 as Business Source License 1.1 with a single-node Community License grant. Record the license file from the app image or source at the pinned release before admission.

## Acceptance plan

`experiments/emqx/README.md` will define a disposable Swarm run with a fresh EMQX data volume and a synthetic MQTT client. Acceptance requires manifest and option tests, task-spec isolation assertions, MQTT publish/subscribe from Core-side and LAN-side test networks, dashboard access through Core-authorized ingress, direct dashboard denial, wrong-app and expired-session denial, restart with retained-message recovery, controller restart, and verified volume ownership. Capture app source SHA, image index and platform digests, Engine version, test network topology and sanitized results. Do not mount hardware, use production storage, expose production ports, or attach the production Swarm.

## Source evidence

- [EMQX app v0.10.1 release](https://github.com/hassio-addons/app-emqx/releases/tag/v0.10.1)
- [Pinned app manifest](https://github.com/hassio-addons/app-emqx/blob/e0d0d4f3c65d0212347b093724d1b8a036f5578c/emqx/config.yaml)
- [Pinned EMQX app documentation](https://github.com/hassio-addons/app-emqx/blob/e0d0d4f3c65d0212347b093724d1b8a036f5578c/emqx/DOCS.md)
- [Official EMQX Docker persistence and network guidance](https://docs.emqx.com/en/emqx/latest/get-started/deploy/install-docker.html)
- [Official EMQX default listener address](https://docs.emqx.com/en/emqx/latest/guides/access-control/security-profile.html)
