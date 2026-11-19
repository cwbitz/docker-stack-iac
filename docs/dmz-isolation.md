# DMZ isolation for the downloaders

qBittorrent and SABnzbd are the two components that process untrusted content, so
they can be placed on a dedicated VLAN (the router's DMZ zone) instead of the
main LAN. This page describes what that placement does, what it does not cover,
and the host-side control that closes the remaining path.

## What the VLAN placement covers

Both containers join `macvlan_net`, which is created from the per-host
`docker_networks.macvlan` entry (`subnet` / `gateway`) on its `parent`
interface. Pointing that parent at a trunked VLAN sub-interface (`eth0.70`)
puts their only physical leg on the DMZ:

- the frame leaves the host tagged for the DMZ VLAN, so the router's inter-VLAN
  policy decides everything that leaves the host;
- the container gets a real address from the DMZ subnet (`macvlan_ip`), so the
  router can apply per-host rules and port forwards to it;
- the host itself is not reachable on that address (a macvlan child cannot talk
  to its parent's own stack), so the DMZ container does not gain the host's
  management plane.

The WebUI stays reachable at its usual hostname: Traefik is on `ingress_net`,
reaches the container over that bridge, and the `Host(...)` rule and
`ip-allowlist-private` middleware are unchanged. The UI therefore never travels
over the DMZ VLAN.

## What it does not cover

The downloaders also keep a Docker bridge leg (`ingress_net`). That segment lives
**inside the host kernel**: the switch and the router never see that traffic, so
no inter-VLAN rule can filter it. A compromised container can reach every peer on
that bridge and the host's bridge gateway, regardless of its DMZ address.

`downloader_isolation_enabled` (default `false`) closes that path on the host:

- the downloaders keep only `ingress_net` (no `hms_net`), so the arr apps and
  Traefik still reach them by container name while the media services are no
  longer on their segment;
- each downloader's `ingress_ip` is pinned (`apps.hms.<name>.ingress_ip`) so the
  rules do not follow a shifting Docker-assigned address;
- the `isolation` task renders `/usr/local/sbin/downloader-isolation.sh` and a
  `downloader-isolation.service` oneshot (`After=`, `Requires=docker.service`,
  enabled at boot, `ExecStop` removes the rules), which owns an iptables chain
  and drops **new** connections from those addresses toward `10.0.0.0/8`,
  `172.16.0.0/12` and `100.64.0.0/10` in both `DOCKER-USER` and `INPUT`.

Replies are untouched, so the arr apps still poll the downloader and Traefik
still serves its UI; the downloader cannot initiate toward anything, including
the host.

Docker enables `br_netfilter`, so bridged IPv4 traffic reaches the host's
`forward`/`input` hooks; that is what makes the chain effective on intra-bridge
traffic. The macvlan leg is outside the host stack, so this control deliberately
does nothing to it — that part is the VLAN and the router's policy.

Both downloaders must have a working macvlan egress before this is enabled (the
task asserts it): their DNS and their own internet traffic leave through the
macvlan gateway, otherwise the rules would cut them.

## Host prerequisites

- the switch port is a trunk carrying the DMZ VLAN tagged (the main LAN stays the
  untagged/native VLAN so the management address keeps working);
- the VLAN sub-interface exists at boot and is up before Docker starts;
- `docker_networks.macvlan.parent` names that sub-interface and
  `docker_networks.macvlan.subnet` / `.gateway` match the DMZ;
- `docker_networks.macvlan.dns` (or the gateway) answers DNS from the DMZ;
- the DMZ address is pinned and reserved outside the router's DHCP pool;
- the router allows what the downloaders still need (WAN egress, DNS, the
  inbound peer port) and nothing toward other VLANs.

## Verification

Run from inside each downloader:

```sh
docker exec qbittorrent sh -c 'for t in sonarr:8989 traefik:8081 172.22.0.1:22; do \
  h=${t%:*}; p=${t#*:}; nc -z -w2 "$h" "$p" 2>/dev/null \
  && echo "REACH $t" || echo "blocked $t"; done'
```

Expected with the isolation on: `blocked` for every inner service and the host
gateway, `REACH` only for the DMZ default gateway and the internet. From the arr
container the downloader's `:8080` must still answer, and Traefik must still
serve the UI.

Rollback: set `downloader_isolation_enabled: false` and re-run the `isolation`
tag (the unit is stopped, its `ExecStop` removes the rules, then the script and
unit are deleted).
