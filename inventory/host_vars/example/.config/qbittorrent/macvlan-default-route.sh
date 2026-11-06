#!/bin/sh
# Set the container's default route through the macvlan gateway. The linuxserver
# container runs this from /custom-cont-init.d when qBittorrent uses macvlan.
# Replace the address and gateway with this host's macvlan subnet values.
set -eu

ip_addr="192.0.2.50"
gateway="192.0.2.1"

[ -n "$ip_addr" ] || exit 0

dev="$(ip -4 -o addr show | awk -v ip="$ip_addr" '$4 ~ ("^" ip "/") {print $2; exit}')"
if [ -z "$dev" ]; then
  echo "[macvlan-route] $ip_addr is not assigned, leaving the default route unchanged"
  exit 0
fi

ip route replace default via "$gateway" dev "$dev"
echo "[macvlan-route] default via $gateway dev $dev"
