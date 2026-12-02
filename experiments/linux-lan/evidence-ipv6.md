# VLAN 14 IPv6-only discovery observations

December 2, 2026. This experiment reused the two authorized Debian guests on VLAN 14 with Docker Engine 29.9.3 amd64 and the stock Home Assistant Core 2026.11.3 image pinned in the [Phase 0 baseline](../../docs/versions.md). The Core guest had `fe80::66:4dff:fe89:9da0%ens18` and worker had `fe80::f6:abff:fec3:391a%ens18`. Both applications used the verified interface and existing link-local addresses. Timestamps are UTC.

## IPv6 packets and descriptor

A scoped UDP receiver on the Core guest independently received both groups from worker link-local source and scope ID 2. The worker also served a direct IPv6 descriptor request from the Core guest in the preflight.

With stock Core running on host networking, the Core guest's actual `ens18` capture showed the following.

| UTC | Source and destination | Observation |
| --- | --- | --- |
| 08:32:06.218 | `[fe80::f6:abff:fec3:391a]:5353` to `[ff02::fb]:5353` | Hop limit 255 and named DNS-SD PTR, SRV, TXT and AAAA records. The fixture supplies the one link-local AAAA address. |
| 08:32:06.670 | `[fe80::f6:abff:fec3:391a]:43688` to `[ff02::c]:1900` | Hop limit 1 and an IPv6 SSDP NOTIFY from the named fixture. |

## Stock Core diagnostics

The stock administrator WebSocket subscriptions acknowledged and returned these matching records at 08:32:50–51. The authenticated probe exited zero. The private app API overlay service had one of one running tasks during this observation. The web session connected to the same guest's IPv4 Core URL. Both returned discovery records describe IPv6.

```json
{
  "run": "ipv6-live-8df89a9a",
  "core": "10.0.14.50",
  "mdns": {
    "name": "hassfleet-ipv6-live-8df89a9a._esphomelib._tcp.local.",
    "type": "_esphomelib._tcp.local.",
    "ip_addresses": ["fe80::f6:abff:fec3:391a%2"]
  },
  "ssdp": {
    "name": "hassfleet-ipv6-live-8df89a9a",
    "location": "http://[fe80::f6:abff:fec3:391a%2]:18084/ipv6-live-8df89a9a.xml",
    "st": "upnp:rootdevice"
  }
}
```

At 08:32:16 the worker recorded an HTTP 200 descriptor request from Core’s link-local address. Core resolved interface scope ID 2 for the SSDP descriptor and reported its synthetic friendly name. The test used unsolicited SSDP advertisements. Active M-SEARCH response handling was outside the fixture profile.

## Concurrent browser-driven app run

A second fixture with marker `ipv6-live-8df89a9a-b` supplied a fresh IPv6-only AAAA record. The Core guest’s `ens18` capture saw the new mDNS advertisement to `ff02::fb:5353` at 08:39:19.864 and SSDP NOTIFY to `ff02::c:1900` at 08:39:20.317. The worker recorded Core’s scoped IPv6 descriptor GET 200 at 08:39:20.

After the stock browser Start action succeeded, the manager showed both the real `core-mosquitto` service and its `hflc-8df89a9a-app-api` overlay service at 1/1. On that same Core instance, the bounded diagnostic probe at 08:40:08.035–08.783 returned the new mDNS marker with `fe80::f6:abff:fec3:391a%2` and the named SSDP root device at `http://[fe80::f6:abff:fec3:391a%2]:18084/ipv6-live-8df89a9a-b.xml`. Its exit status was zero. The app's browser lifecycle then resumed.

The IPv6 descriptor listener closed and both IPv6 staging directories were removed. The guest interfaces and addresses stayed in their existing configuration.

## Scope

The diagnostic mDNS subscription sees records before Core's integration-discovery code searches for a non-link-local primary address. A valid link-local-only mDNS record can appear in diagnostic observations while the integration path skips it. The fixture supplies protocol markers and a static UPnP description. Actual device enrollment, routed IPv6, cross-link multicast, Matter commissioning and Thread reachability require their own evidence. [Core processing](https://github.com/home-assistant/core/blob/92da9f154079459b9e547126f9bd9fce726de16a/homeassistant/components/zeroconf/discovery.py#L136-L165), [Core diagnostic dispatch order](https://github.com/home-assistant/core/blob/92da9f154079459b9e547126f9bd9fce726de16a/homeassistant/components/zeroconf/discovery.py#L331-L351), [SSDP scope repair](https://github.com/StevenLooman/async_upnp_client/blob/0.49.0/async_upnp_client/ssdp.py#L70-L91).
