# Host-networked ingress on the two-guest Linux lab

On December 2, 2026 (America/Denver), the assigned amd64 Debian guests ran Docker Engine 29.9.3. The manager ran the stock Home Assistant Core 2026.11.3 Swarm task on its host network and exposed the trusted gateway only on manager loopback. The worker ran the pinned File editor 6.3.1 task and a separate WebSocket echo task on private overlays. The gateway used Core's manager-local Unix socket to resolve authenticated users. See the [harness](README.md) and [image pins](guest.sh).

The manager retained 555 MiB available memory and 4.1 GiB free disk with the two lab Core instances active. The worker retained 413 MiB available memory and 2.3 GiB free disk after the ingress checks.

## Sanitized assertions

```text
PASS worker hassfleet-phase0-worker 10.0.14.199 on the assigned two-guest lab
PASS worker did not reach the manager LAN gateway port; File editor denied a separate overlay peer
PASS manager hassfleet-phase0-core 10.0.14.50 on the assigned two-guest lab
PASS manager polls the authenticated Supervisor through a loopback-only binding
PASS worker File editor with stock ACL denies its cross-guest gateway
PASS exact gateway task address allows the cross-guest relay
PASS File editor listener denies sibling options and manager API
PASS echo task starts on worker with its own app token
PASS stock Core denies restricted session to a standard user
PASS owner reaches stock File editor HTML over Swarm; absent/invalid cookies and a valid standard-user cookie are denied
PASS stock Core forwards authenticated text and binary WebSocket frames across Swarm
PASS cookieless WebSocket yields no app frames and closes (ERROR)
PASS manager runs the stock Core task in host mode, using bridge gateway and private reverse socket
```

The File editor check covers its genuine HTML entry point. A separate app fixture exercises WebSocket text and binary data. In the cookieless check, the stock Core downstream upgrade occurred before the upstream rejection, and the client closed on a protocol error without delivering app frames. LAN discovery, browser asset forwarding, automatic relay readdressing, and fencing are separate acceptance surfaces.

## Cleanup

```text
PASS removed the owned ingress lab objects and scratch
PASS identified two-guest Swarm remains available after ingress cleanup
PASS no ingress run tasks on worker and owned staging removed
```
