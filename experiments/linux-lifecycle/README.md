# Native lifecycle with host-networked Core on Linux

This adapter repeats the [native Mosquitto lifecycle experiment](../lifecycle/README.md) on two explicitly assigned, disposable Linux guests. The outer Proxmox host and existing Swarms stay outside the harness. A fresh stock Core uses the manager's host network and binds its UI to loopback and the assigned guest LAN address. A caps-dropped gateway binds directly to `127.0.0.1:18082` and serves the existing lifecycle contract. It sees only the fixed-operation broker socket. The broker has the local lab Engine socket and no network. The app and its scoped API use a distinct private overlay. The second guest independently tests MQTT and denial of access to the loopback gateway.

[Linux guest API evidence](evidence.md) and the [in-guest browser transcript](evidence-browser.md) record the two verified native paths.

## Prerequisites and stages

The lab owner must assign both guest SSH destinations, verified hostnames, IPv4 addresses, and a fresh staging directory. Prepare a disposable two-node Swarm first with those addresses, a manager listening at port 2377, and an unoccupied `/lab` on the manager for the existing broker's fixed bind paths. The scripts require Bash, OpenSSL, curl, iproute2 and local root access to Docker on the guests, plus pinned Playwright CLI and Chromium on the operator workstation. Use a disposable account and invalidate it during lab teardown.

1. Stage the repository's `experiments/` tree at the assigned path on both guests, preserving sibling directories. Generate one eight-hex-character run ID and use it for the full experiment. The commands below show the argument order. Replace the placeholders with the lab owner's assignments.

   ```bash
   bash experiments/linux-lifecycle/guest.sh preflight manager "$RUN_ID" "$MANAGER_NAME" "$MANAGER_IP" "$WORKER_NAME" "$WORKER_IP"
   bash experiments/linux-lifecycle/guest.sh preflight worker "$RUN_ID" "$WORKER_NAME" "$WORKER_IP" "$MANAGER_NAME" "$MANAGER_IP"
   bash experiments/linux-lifecycle/guest.sh setup manager "$RUN_ID" "$MANAGER_NAME" "$MANAGER_IP" "$WORKER_NAME" "$WORKER_IP"
   ```

   Run manager and worker commands locally on their respective approved guests, typically through SSH. After the manager reports ready, create a local browser tunnel. Leave it open in its own shell while running the browser phases.

   ```bash
   ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:18124:127.0.0.1:18123 "$MANAGER_SSH"
   ```

2. Pipe the output of the manager's `guest.sh owner-password manager ...` command over SSH into the local `browser.sh` onboarding. This output is sensitive fixture data, so it should go directly to stdin of the next command. The browser uses the stock HA UI and leaves analytics off.

   ```bash
   ssh "$MANAGER_SSH" ".../guest.sh owner-password manager $RUN_ID $MANAGER_NAME $MANAGER_IP $WORKER_NAME $WORKER_IP" |
       bash experiments/linux-lifecycle/browser.sh "$RUN_ID" 18124 onboard
   ```

3. Run `browser.sh "$RUN_ID" 18124 PHASE` sequentially for `install`, `configure`, and `start`. After each phase, independently run the manager's `guest.sh check manager ... PHASE`. The installed image must be the pinned Mosquitto digest and have zero replicas until Start. Start must result in one local task with `require_certificate true` in the real generated configuration. A disposable self-signed certificate enables TLS configuration while the test MQTT exercise uses the separate private plain listener.
4. With Mosquitto running, pipe `guest.sh mqtt-password manager ...` from the manager to `guest.sh overlay-check worker ...` on the worker. The worker must fail to connect to the gateway at the manager's LAN address and exchange authenticated MQTT on the private overlay. Keep Core and Mosquitto running during the [LAN discovery experiment](../linux-lan/README.md). The manager owner password lives only under the mode-0700 run scratch at `/var/tmp/hassfleet-linux-lifecycle-$RUN_ID/owner-password`.
5. Continue browser phases `logs`, `stop`, `remove`, and `catalog-reset`. Run the manager's independent checks after `stop` and `remove`. The actual task must stop on the reachable owning node. Uninstall must remove the service and the native catalog must offer to install it again. The fixture serves bounded snapshots of actual app logs.
6. Run `browser.sh "$RUN_ID" 18124 close`, close the tunnel, then run the manager's `guest.sh cleanup manager ...` when no other approved test is using Core. This removes the per-run containers, overlay, state directory, and `/lab` only when the guard marker belongs to this run. VM shutdown and cluster teardown are separate owner actions.

Record the two guest identities, Core host-network inspection, browser phase results, manager checks and worker overlay result. Keep credential commands and raw logs out of the evidence. This adapter exercises one app on the reachable manager with the worker as a data-plane peer. It does not implement placement migration, fencing, CephFS, app ingress, or general Supervisor semantics.

## Browser inside the Linux manager

Use this path when displaying Chromium locally on the isolated manager avoids forwarding frontend assets over a slow relay. Distro Chromium runs with its sandbox enabled under UID 65534 and uses a disposable home. It connects to Core directly at `127.0.0.1:18123` and passes through the stock owner UI. The operator gates live in a separate directory that the browser can read. Only the lab operator acknowledges the gates.

1. Install the Debian `nodejs`, `chromium`, and `chromium-sandbox` packages on the assigned disposable manager. Run `dpkg-query -W nodejs chromium chromium-sandbox` to record the exact installed versions.
2. Create `/var/tmp/hassfleet-browser-$RUN_ID` and download the [Playwright Core 1.62.0 package](https://registry.npmjs.org/playwright-core/-/playwright-core-1.62.0.tgz) there. Verify the package before extracting it. The SHA-512 digest in base64 is `nsNRyq0r2zsG8AcRHWknc9QRA5XCueC7gWMrs+Gx2tlZn9hcl8zudfh00lhJPY1DE7NmZ6bDsT9g2yey8mXljA==`. Use `openssl dgst -sha512 -binary playwright.tgz | openssl base64 -A` and extract to the run directory so it contains `package/index.mjs`.
3. Create `gates` as root-owned mode 0755 and `profile` as mode 0700 owned by UID and GID 65534 under the run directory. Make the staged source and verified package readable to that account. Start with fresh Core config. Keep port 18123 reachable only from the explicitly assigned worker via the lab's scoped rule and from local loopback. Pipe `guest.sh owner-password manager ...` directly into the unprivileged driver.

   ```bash
   sudo bash guest.sh owner-password manager "$RUN_ID" "$MANAGER_NAME" "$MANAGER_IP" "$WORKER_NAME" "$WORKER_IP" |
       sudo -u nobody env HOME="$BROWSER_RUN/profile" TMPDIR="$BROWSER_RUN/profile" \
       /usr/bin/node browser_guest.mjs "$RUN_ID" onboard "$MANAGER_IP"
   ```

4. Each successful browser mutation names its phase. Independently run the manager's `guest.sh check ... PHASE` for `install`, `configure`, `start`, `stop`, and `remove`. After each check succeeds, the lab operator creates the matching empty file in `gates/`. Hold `start` during concurrent LAN or worker overlay checks. The driver verifies that the actual browser submitted an accepted Core WebSocket operation for each mutation. The Configuration tab's TLS-certificate switch must change from false to true. For the stock HTTP configuration trial, the driver checks the pending values before selecting Confirm and only accepts the assigned port and listen addresses.
5. If the browser process is interrupted, use `login` instead of `onboard` once the owner exists. Use `configure` after independently verifying a successful install and the unchanged initial option. Confirm the final `BROWSER PASS catalog-reset` and successful browser exit. Tear down the run and remove its exact firewall rule after the listeners stop, along with staged sources, gated profile and extracted Playwright package.

Run the protocol and assertion compatibility tests with `node --test experiments/linux-lifecycle/test_browser_guest.mjs`.

## Stock Core API fallback

When an SSH relay cannot load the stock browser UI, run `assert_core.py` on the signed-off manager in the pinned Core image using host networking, a read-only root filesystem, and no capabilities. Mount the script as readable test source at `/probe.py` and the existing private owner password as a read-only file at `/owner-password`.

```bash
sudo docker --host unix:///var/run/docker.sock run --rm --network host --read-only --cap-drop ALL \
  --security-opt no-new-privileges \
  --mount "type=bind,source=$STAGED_ASSERT_CORE,target=/probe.py,readonly" \
  --mount "type=bind,source=/var/tmp/hassfleet-linux-lifecycle-$RUN_ID/owner-password,target=/owner-password,readonly" \
  --entrypoint python \
  ghcr.io/home-assistant/home-assistant@sha256:24e541ddae5818bf8eb27898b9ba00d0c344a655aa5097e9e9bd4b19356be847 \
  -u -B /probe.py start --password-file /owner-password
```

After collecting independent manager, worker and concurrent LAN evidence, repeat this command with `finish` to stop and uninstall. Run the assigned manager's `guest.sh check ... remove` independently. This exercises real Core owner OAuth, Supervisor WebSocket routes and the authenticated Core HTTP log route. The live Linux browser remains a separate check.

## Checks

```bash
bash experiments/linux-lifecycle/test.sh
shellcheck experiments/linux-lifecycle/*.sh
```

The local guard test supplies synthetic host and Engine identities and checks that rejecting the wrong host or address happens before an Engine connection. It cannot substitute for a guest lifecycle run.
