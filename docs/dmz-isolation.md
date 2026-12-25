# DMZ isolation for macvlan containers

Containers placed on a dedicated VLAN (the router's DMZ zone) — for example the
untrusted-content downloaders qBittorrent and SABnzbd — join `macvlan_net`
instead of the main LAN. This page describes what that placement covers, what it
does not cover, and the optional host-side control that closes the remaining
path for every enabled macvlan container.

## What the VLAN placement covers

Each container joins `macvlan_net`, which is created from the per-host
`docker.networks.macvlan` entry (`subnet` / `gateway`) on its `parent`
interface. Pointing that parent at a trunked VLAN sub-interface (`eth0.70`)
puts its only physical leg on the DMZ:

- the frame leaves the host tagged for the DMZ VLAN, so the router's inter-VLAN
  policy decides everything that leaves the host;
- the container gets a real address from the DMZ subnet (`macvlan_ip`), so the
  router can apply per-host rules and port forwards to it;
- the host itself is not reachable on that address (a macvlan child cannot talk
  to its parent's own stack), so the DMZ container does not gain the host's
  management plane.

When `use_macvlan` is enabled a container template attaches only `macvlan_net`
and no Docker bridge leg. The downloaders' WebUI routers are rendered into the
managed Traefik dynamic file `internal_hosts.yml` from their `macvlan_ip`
values, so the UI travels over the DMZ VLAN rather than a host bridge.

## What it does not cover

In non-macvlan mode a downloader attaches `ingress_net`; that segment lives
**inside the host kernel**, so the switch and router never see that traffic and
no inter-VLAN rule can filter it. In macvlan mode the container is single-homed
on `macvlan_net` (no `ingress_net`) and the isolation task/script filters the
pinned `macvlan_ip` addresses for any traffic that reaches the host stack; the
macvlan wire path itself stays outside host netfilter and is enforced by the
VLAN and router policy.

`docker.macvlan_isolation` (default `false`) closes that path on the host:

  discovers every enabled container in `apps` with `use_macvlan: true`, requires
  a pinned `macvlan_ip`, and splits the addresses into IPv4/IPv6 sets;
- the `macvlan_isolation` task (in the `docker` role) renders
  `/usr/local/sbin/macvlan-isolation.sh` and a `macvlan-isolation.service`
  oneshot (`After=`, `Requires=docker.service`, enabled at boot, `ExecStop`
  removes the rules), which owns the `MACVLAN-ISOLATION` iptables/ip6tables
  chain and drops **new** connections from those addresses toward the private,
  link-local, CGNAT and loopback ranges:

  - IPv4: `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`,
    `169.254.0.0/16`, `100.64.0.0/10`, `127.0.0.0/8`
  - IPv6: `fc00::/7`, `fe80::/10`, `::1/128`

  in both `DOCKER-USER` (when that chain exists) and `INPUT`.

Replies are untouched, so the arr apps still poll the downloaders and Traefik
still serves their UIs; the container cannot initiate toward the host or the
Docker bridges.

Docker enables `br_netfilter`, so bridged IPv4 traffic reaches the host's
`forward`/`input` hooks; that is what makes the chain effective on intra-bridge
traffic. The macvlan leg is outside the host stack, so this control deliberately
does nothing to it — that part is the VLAN and the router's policy.

The isolation task asserts that every enabled macvlan container has a pinned
`macvlan_ip`; it does not test DNS or egress reachability.
Verify that each macvlan container's DNS and internet traffic leave through the
macvlan gateway manually before enabling isolation, otherwise the rules could
cut them.

## Host prerequisites

- the switch port is a trunk carrying the DMZ VLAN tagged (the main LAN stays the
  untagged/native VLAN so the management address keeps working);
- the VLAN sub-interface exists at boot and is up before Docker starts;
- `docker.networks.macvlan.parent` names that sub-interface and
  `docker.networks.macvlan.subnet` / `.gateway` match the DMZ;
- `docker.networks.macvlan.dns` (or the gateway) answers DNS from the DMZ;
- the DMZ address is pinned and reserved outside the router's DHCP pool;
- the router allows what the containers still need (WAN egress, DNS, the
  inbound peer port) and nothing toward other VLANs.

## Verification

Run from inside a macvlan container:

```sh
docker exec qbittorrent sh -c 'for t in sonarr:8989 traefik:8081 172.22.0.1:22; do \
  h=${t%:*}; p=${t#*:}; nc -z -w2 "$h" "$p" 2>/dev/null \
  && echo "REACH $t" || echo "blocked $t"; done'
```

Expected with the isolation on: `blocked` for every inner service and the host
gateway, `REACH` only for the DMZ default gateway and the internet. From the arr
container the downloader's `:8080` must still answer, and Traefik must still
serve the UI.

Rollback: set `docker.macvlan_isolation: false` and re-run the `macvlan_isolation`
tag (the unit is stopped, its `ExecStop` removes the rules, then the script and
unit are deleted).
