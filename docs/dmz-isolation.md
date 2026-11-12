# DMZ isolation for the downloaders

qBittorrent and SABnzbd are the two components that process untrusted content, so
they can be placed on a dedicated VLAN (the router's DMZ zone) instead of the
main LAN. This page describes what that placement does, what it does not cover,
and the host-side ruleset that closes the remaining path.

## What the VLAN placement covers

Both containers join `macvlan_net`, which is created on
`docker_network_macvlan_parent` with the per-host `docker_network_macvlan_subnet`
/ `_gateway`. Pointing that parent at a trunked VLAN sub-interface (`eth0.70`)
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

The downloaders also keep Docker bridge legs (`ingress_net`, and `hms_net` while
a component still shares that network). Those segments live **inside the host
kernel**: the switch and the router never see that traffic, so no inter-VLAN rule
can filter it. A compromised container can reach every peer on those bridges and
the host's bridge gateways, regardless of its DMZ address.

Two controls close that path:

1. **Trim the attachments.** The arr apps and Traefik all share `ingress_net`, so
   a downloader needs no `hms_net` leg to be reachable at
   `qbittorrent:8080` / `sabnzbd:8080`. Drop `hms_net` from the downloader
   compose files and the media services are no longer on its segment.
2. **Filter the remaining bridge source addresses on the host.** Pin each
   downloader's `ingress_ip` (`apps.hms.<name>.ingress_ip`) so the rule does not
   follow a shifting Docker-assigned address, then drop *new* connections that
   originate from them. Replies keep working, so the arr apps can still poll the
   downloader while the downloader cannot initiate toward anything.

Docker enables `br_netfilter`, so bridged IPv4 traffic reaches the host's
`forward`/`input` hooks; that is what makes the rules below effective on
intra-bridge traffic.

## Host ruleset

Requires the `nftables` package (not installed by this project). Addresses and
interface names below are placeholders: use the host's DMZ subnet and the pinned
`ingress_ip` values.

```nft
table inet dmz_downloads {
  set downloaders {
    type ipv4_addr
    elements = { 192.0.2.87, 192.0.2.88 }
  }

  chain input {
    type filter hook input priority filter; policy accept;
    ip saddr @downloaders ct state new drop
  }

  chain forward {
    type filter hook forward priority filter; policy accept;
    ip saddr @downloaders ct state new drop
  }
}
```

On a host without `nftables`, the same two rules fit Docker's own chain, which
Docker never flushes:

```sh
iptables -I DOCKER-USER -s 192.0.2.87 -m conntrack --ctstate NEW -j DROP
iptables -I DOCKER-USER -s 192.0.2.88 -m conntrack --ctstate NEW -j DROP
iptables -I INPUT      -s 192.0.2.87 -m conntrack --ctstate NEW -j DROP
iptables -I INPUT      -s 192.0.2.88 -m conntrack --ctstate NEW -j DROP
```

`DOCKER-USER` rules are not persistent: load them from a systemd oneshot (or
`iptables-save`/`iptables-restore`) so a host reboot does not silently remove the
policy. The rules belong to the host supply layer, like UFW/fail2ban; the deploy
does not install them.

## Host prerequisites

- the switch port is a trunk carrying the DMZ VLAN tagged (the main LAN stays the
  untagged/native VLAN so the management address keeps working);
- the VLAN sub-interface exists at boot and is up before Docker starts;
- `docker_network_macvlan_parent` names that sub-interface and
  `docker_network_macvlan_subnet` / `_gateway` match the DMZ;
- `docker_network_macvlan_dns` (or the gateway) answers DNS from the DMZ;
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

Expected after the change: `blocked` for every inner service and the host
gateway, `REACH` only for the DMZ default gateway and the internet. From the arr
container the downloader's `:8080` must still answer (reply traffic is allowed).
