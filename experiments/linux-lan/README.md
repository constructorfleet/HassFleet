# Linux guest LAN and ownership experiments

This directory contains synthetic endpoints for the isolated two-guest Phase 0 lab on `10.0.14.0/24`. Run Core with fresh configuration and a disposable administrator account. Give the other guest the discovery fixture. The fixture points only at itself. No delivered program configures hypervisors, changes firewalls, or contacts a physical device.

## Discovery observed by stock Core

1. Confirm both assigned IPv4 addresses, their guest interfaces and that they face the same isolated LAN. Confirm these guests have no route to trusted HA, Ceph or hardware networks beyond what the lab owner explicitly allowed. On the Core guest, confirm the task is host-networked, the Core API endpoint is accessible over its assigned guest address and the private Supervisor gateway is already reachable.
2. Keep `default_config:` enabled or explicitly enable `zeroconf:` and `ssdp:` in lab Core. On the fixture guest, install pinned requirements in a Python 3.11+ venv. Choose a new run ID every run, shared by both commands.

   ```sh
   python3 -m venv /tmp/hassfleet-lan-venv
   /tmp/hassfleet-lan-venv/bin/pip install -r requirements.txt
   /tmp/hassfleet-lan-venv/bin/python advertise.py \
     --listen "$FIXTURE_IP" --run-id "$TEST_RUN"
   ```

3. Create a disposable administrator access token in lab Core. Read the token from a prompt or pass it from a protected fixture. Do not write it into command arguments or transcripts. Run the probe from either guest with the fixture active.

   ```sh
   read -rs -p "Disposable HA token: " HASSFLEET_LAB_HA_TOKEN
   export HASSFLEET_LAB_HA_TOKEN
   /tmp/hassfleet-lan-venv/bin/python discover.py \
     --core "$CORE_IP" --fixture "$FIXTURE_IP" --run-id "$TEST_RUN"
   unset HASSFLEET_LAB_HA_TOKEN
   ```

4. Require a zero exit status and matching records from both stock Core subscriptions. Record source and task IDs, Linux network attachment, system and image pins, and concurrent native Supervisor/app reachability. The fixture advertises an ESPHome service type as a diagnostic marker. Leave any discovered ESPHome device unconfigured. The SSDP fixture sends NOTIFY to the standard multicast group and serves a synthetic device description. The check verifies advertisement reception rather than SSDP M-SEARCH replies. [Core Zeroconf diagnostics](https://github.com/home-assistant/core/blob/2026.11.3/homeassistant/components/zeroconf/websocket_api.py), [Core SSDP diagnostics](https://github.com/home-assistant/core/blob/2026.11.3/homeassistant/components/ssdp/websocket_api.py).
5. Use a short run on the actual guest interface when packet evidence is needed.

   ```sh
   sudo timeout 30 tcpdump -ni "$CORE_LAN_IF" -s 0 -c 30 \
     "src host $FIXTURE_IP and (udp port 5353 or udp port 1900)"
   ```

   For IPv6, use assigned guest-local IPv6 addresses. Record `ip -6 addr show dev "$CORE_LAN_IF"` and run `ping -6 -I "$CORE_LAN_IF" -c 3 "$FIXTURE_IPV6"` from the Core guest. Label link-local and routable results separately. The command above uses IPv4. The scoped IPv6 multicast test below has its own evidence. Matter/Thread has a separate acceptance row. Nearby production Matter fabrics and radios stay outside the lab.

## IPv6-only link-local multicast

Use the same guest and capture boundaries. Supply the worker's existing unscoped link-local address and its verified interface name. Keep the IPv6 run ID distinct from IPv4 runs and keep the listener limited to a bounded test window.

```sh
python3 advertise.py --listen "$WORKER_LINK_LOCAL" --interface "$WORKER_LAN_IF" \
  --port 18084 --run-id "$RUN_V6" --duration 150
```

From the Core guest, reuse the disposable admin credential through the existing environment-variable flow and run:

```sh
python3 discover.py --core "$CORE_IP" --core-port "$CORE_PORT" \
  --fixture-ipv6 "$WORKER_LINK_LOCAL" --descriptor-port 18084 --run-id "$RUN_V6"
```

Capture mDNS destination `ff02::fb` port 5353 and SSDP destination `ff02::c` port 1900 on the Core guest's actual LAN interface. Keep the capture filtered to the fixture's link-local source.

```sh
sudo timeout 35 tcpdump -ni "$CORE_LAN_IF" -l -vv \
  "ip6 and src host $WORKER_LINK_LOCAL and (udp port 5353 or udp port 1900)"
```

The probe checks only the named fixture and link-local source. It distinguishes decoded SSDP metadata (`ssdp_notice`) from a named device event (`ssdp`), which indicates Core obtained and parsed the descriptor. A full result requires both matched diagnostic subscriptions. The authenticated WebSocket may still connect to Core over IPv4. Its two events describe local IPv6 discovery, and the packet capture confirms multicast transport.

Current Core's Zeroconf diagnostics publish these records before the integration discovery path selects a non-link-local primary address. A diagnostic event with only a link-local address therefore leaves device integration and commissioning unproven. The scope here is one LAN link. Routed IPv6, multi-link delivery and Matter/Thread require independent evidence. [mDNS RFC 6762](https://datatracker.ietf.org/doc/html/rfc6762), [UPnP IPv6 scope](https://upnp.org/specs/arch/UPnP-arch-DeviceArchitecture-v2.0-20140901.pdf#page=113), [Core Zeroconf flow](https://github.com/home-assistant/core/blob/92da9f154079459b9e547126f9bd9fce726de16a/homeassistant/components/zeroconf/discovery.py#L136-L165).

## Effect witness during a management partition

The witness accepts a bounded synthetic write only from the guest IP and positive integer generation in its protected policy file. It logs each decision with the real TCP source and UTC. A policy-file update is a lab operator action and does not fence processes, storage, or a physical radio. Keep the witness on the surviving guest and bind it only to the lab IP. Restrict its port to the two guests using the lab network isolation.

1. Verify guest identities and record the initial old and survivor Swarm node IDs. Pin the disposable writer service to the old node ID. Make the same fixture files available at one read-only path on both guests. Select the Core image by digest from the [Phase 0 pins](../../docs/versions.md), or use another pinned Python base approved for the lab.
2. Create a private operator state directory outside the writer's mount. Start the witness with the initial policy. Create one host-networked writer service and confirm repeating generation 1 writes.

   ```sh
   umask 077
   mkdir -p "$WITNESS_STATE"
   printf '{"peer":"%s","generation":1}\n' "$OLD_IP" > "$WITNESS_STATE/owner.json"
   python3 witness.py serve --listen "$SURVIVOR_IP" --run-id "$TEST_RUN" \
     --policy "$WITNESS_STATE/owner.json"
   ```

   In a separate terminal on the disposable manager:

   ```sh
   docker service create --name "hf-witness-$TEST_RUN" \
     --network host --replicas 1 --restart-condition none \
     --constraint "node.id==$OLD_NODE" \
     --mount "type=bind,source=$FIXTURE_PATH,target=/probe,readonly" \
     --entrypoint python3 "$PYTHON_IMAGE" /probe/witness.py write \
     --address "$SURVIVOR_IP" --source "$OLD_IP" --run-id "$TEST_RUN" \
     --generation 1 --attempts 300
   ```

3. On the **disposable old worker** only, temporarily block its OUTPUT TCP traffic to the disposable manager IPv4 address on port 2377, leaving port 18081 reachable. Use a rule with a unique run label and a cleanup plan. Before applying it, verify `hostname`, `ip route get "$SURVIVOR_IP"`, the manager identity, and that `SURVIVOR_IP` is the manager's actual Swarm address. Capture the exact applied/deleted rule. With iptables, a narrowly scoped rule on that guest is:

   ```sh
   sudo iptables -I OUTPUT 1 -d "$SURVIVOR_IP" -p tcp --dport 2377 \
     -m comment --comment "hassfleet-$TEST_RUN" -j REJECT
   ```

   Keep time-stamped `docker node inspect` and `docker service ps --no-trunc` snapshots. Prove that the manager marks the old node unavailable while the witness still sees accepted writes from the old source. Verify the survivor still has no successor. A timed-out management probe or an inactive replica count is insufficient.

4. Fence using independently verified lab hypervisor power-off or a blocked virtual NIC covering the writer's resource path. Confirm accepted writes stop and record the fence observation. Keep the old placement in force until this point. Then atomically replace the policy and create or update the constrained successor with the survivor source and generation 2.

   ```sh
   printf '{"peer":"%s","generation":2}\n' "$SURVIVOR_IP" > "$WITNESS_STATE/owner.next"
   mv "$WITNESS_STATE/owner.next" "$WITNESS_STATE/owner.json"
   ```

5. Check the generation 2 writer is the sole accepted source. Check the survivor with generation 1 and the former guest with generation 1 each return 403 without changing accepted output. Before reconnecting the old worker for that latter check, retain its exclusion from placement, and stop any old workload with non-witness effects. Treat stale writer reentry as a separate check.
6. Delete only the named fixture service. Remove the exact OUTPUT rule after authorized reconnection of the disposable worker, or demonstrate it was ephemeral and absent after reboot.

   ```sh
   sudo iptables -D OUTPUT -d "$SURVIVOR_IP" -p tcp --dport 2377 \
     -m comment --comment "hassfleet-$TEST_RUN" -j REJECT
   ```

   Stop the witness and revoke the disposable HA credential. Preserve sanitized evidence of pre-partition ownership, accepted old writes during control isolation, blocked placement, independent fencing, sole successor, and stale denial. This covers a synthetic effect on Linux. Qualify CephFS storage and radio-side fencing separately.

## Fixture checks

```sh
python3 -m unittest discover -s experiments/linux-lan
ruff format --check experiments/linux-lan
ruff check experiments/linux-lan
```

See the [VLAN IPv6 observations](evidence-ipv6.md) for wire and stock Core results. The [Desktop Linux smoke](evidence-desktop.md) records separate stock Core discovery and witness HTTP checks. Use the two-guest procedure for Phase 0 acceptance.
