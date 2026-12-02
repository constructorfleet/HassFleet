# Proxmox lab readiness

December 2, 2026. The owner authorized two small disposable Linux VMs on the guest network. The Proxmox connector exposed read-only inventory. A lab token retrieved from the workstation keychain authenticated directly to Proxmox VE 9.2.20 over verified TLS.

The API returned an empty set of effective permission paths on both candidate nodes. Its filtered pool, storage and bridge lists were empty. VM provisioning and the guest network attachment remain blocked on an ACL grant. The preflight made only read requests.

| Resource | Preflight requirement |
| --- | --- |
| Lab resource pool | VM allocation, configuration and power control scoped to the disposable pool. Independent power-off is part of the fence experiment. |
| Lab datastore | Space allocation for two tiny VM disks. Use an existing cloud-init template or an approved file datastore for the checked cloud image and local seed files. |
| Guest attachment | `SDN.Use` on the exact guest attachment. Verify the bridge and VLAN from permitted inventory before applying either VM NIC. |
| VM control | A guest-local SSH key and, if permitted, the guest agent for lab IP discovery or control. Start with Core at 2 GiB RAM and the app worker at 1 GiB RAM. |

Local staging verified the Debian 13 generic-cloud amd64 image dated `20261130-2678` against Debian's SHA-512 manifest. Two small separate NoCloud configs were created locally. Each uses a fresh lab SSH key, receives IPv4 and IPv6 configuration via DHCP or router advertisements, and disables password and root SSH login. The guest network still needs an observed isolation and multicast check. [Debian image checksums](https://cloud.debian.org/images/cloud/trixie/20261130-2678/SHA512SUMS) · [Proxmox VM creation permission checks](https://github.com/proxmox/qemu-server/blob/master/src/PVE/API2/Qemu.pm#L1289-L1294).

See [Linux fixture protocol](../../experiments/linux-lan/README.md) for discovery and the synthetic ownership witness. Its Linux guest and hypervisor tests remain open.
