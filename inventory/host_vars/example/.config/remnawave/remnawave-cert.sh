#!/bin/sh
# Issue/renew the Remnawave HY2 TLS certificate via the Cloudflare DNS-01
# challenge, then publish the PEM files into the directory mounted into the
# panel container. Replace the paths, domain, e-mail and image tag below.
set -eu

CERTBOT_DIR="/home/<data-user>/stacks/remnawave/certbot"
CERT_ROOT="/home/<data-user>/stacks/remnawave/ssl"
DOMAIN="hy2.example.com"
EMAIL="admin@example.com"
IMAGE="certbot/dns-cloudflare:v5.8.0"

mkdir -p "$CERTBOT_DIR/letsencrypt" "$CERT_ROOT"

# certonly --keep-until-expiring only renews when the certificate is near expiry.
docker rm -f remnawave-certbot >/dev/null 2>&1 || true
docker run --rm --name remnawave-certbot \
  -v "$CERTBOT_DIR/letsencrypt:/etc/letsencrypt" \
  -v "$CERTBOT_DIR/cloudflare.ini:/cloudflare.ini:ro" \
  "$IMAGE" \
  certonly --non-interactive --agree-tos --keep-until-expiring \
  --dns-cloudflare --dns-cloudflare-credentials /cloudflare.ini \
  -m "$EMAIL" \
  -d "$DOMAIN"

# Publish real files (dereference the live/ symlinks) for the panel mount.
cp -L "$CERTBOT_DIR/letsencrypt/live/$DOMAIN/fullchain.pem" "$CERT_ROOT/fullchain.pem"
cp -L "$CERTBOT_DIR/letsencrypt/live/$DOMAIN/privkey.pem" "$CERT_ROOT/privkey.pem"
chmod 0644 "$CERT_ROOT/fullchain.pem"
