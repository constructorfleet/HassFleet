# Proxmox Phase 0 lab

December 2, 2026. After the ACL update, the same Keychain token authenticated and could inspect the candidate nodes, lab storage and the guest bridge. Two new disposable VMs were created in the `hassfleet` pool.

| Role | Proxmox host | VMID | Guest IPv4 | vCPU | RAM | Boot disk |
| --- | --- | ---: | --- | ---: | ---: | --- |
| Core and Swarm manager | pve01 | 100 | 10.0.14.50 | 2 | 4 GiB | 10 GiB thin RBD |
| Swarm worker | pve02 | 101 | 10.0.14.199 | 1 | 4 GiB | 8 GiB thin RBD |

Both VMs boot from Debian 13 generic-cloud amd64 build `20261130-2678` with image digest checked against Debian's SHA-512 manifest. Each has one `vmbr0` NIC tagged VLAN 14 and autostart disabled. The Debian images and distinct NoCloud seeds were imported from host-local `hassfleet-staging`. The operating-system disks use the owner-approved `rbd-hdd` datastore. This use of RBD does not exercise a shared app volume or filesystem fencing. [Debian image checksums](https://cloud.debian.org/images/cloud/trixie/20261130-2678/SHA512SUMS).

Both guests received addresses via DHCP and ran pinned Docker Engine 29.9.3. The separate two-node Swarm reported a Ready manager and a Ready worker. Both guests restrict incoming Swarm ports on the guest interface to their assigned peer. The manager reached the worker over IPv4. Each guest pinged the other's IPv6 link-local address three times over `ens18`. Neither guest received a routable IPv6 address in the observed profile. The manager's attempted connection to the Proxmox API across the guest network timed out.

Direct guest SSH from the workstation timed out. Guest commands used the VM-scoped Proxmox Guest Agent API or a workstation-loopback SSH transport backed by that API. The transport was restricted to these two named VMs and verified their guest host keys. This kept the existing VLAN routing and firewall policy in force.

The owner requested 4 GiB per VM during the run. Proxmox queued 4096 MiB on both running guests. The worker applied the setting when restarted after the independent fence. The Core VM applied it after its controlled shutdown and start. Proxmox subsequently reported both VMs running with 4096 MiB active and no pending memory changes. Both guests reported 3922 MiB usable and both Swarm nodes returned to Ready.
