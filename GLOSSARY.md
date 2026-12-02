# HassFleet

HassFleet evaluates running Home Assistant Core and compatible apps across a Docker Swarm.

## Language

**App**

A Home Assistant application described by a repository manifest and delivered as a container image or source build. Existing API routes may use the historical term add-on.

**Compatibility profile**

The set of admitted manifest features, required runtime behavior and tested image versions for an app.

**Owner**

The sole instance allowed to change an app's durable state or operate its assigned hardware.

**Fence**

An independently enforceable action that prevents a previous owner from reaching the state or hardware it could change.
