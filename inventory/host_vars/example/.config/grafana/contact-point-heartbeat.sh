#!/bin/sh
# Exercise the ntfy-warning contact point by asking Grafana to send a test
# notification. The credentials come from the stack .env (see the service unit),
# so this file carries none. Replace the topic if you use a different one.
set -eu

GF_USER="${GF_SECURITY_ADMIN_USER:-admin}"
GF_PW="${GF_SECURITY_ADMIN_PASSWORD:?set GF_SECURITY_ADMIN_PASSWORD in the stack .env}"
NTFY_PW="${NTFY_ALERT_PASSWORD:?set NTFY_ALERT_PASSWORD in the stack .env}"
TOPIC="grafana_alerts"

GF_IP=$(docker inspect grafana --format '{{ (index .NetworkSettings.Networks "ingress_net").IPAddress }}')
NTFY_IP=$(docker inspect ntfy --format '{{ (index .NetworkSettings.Networks "ingress_net").IPAddress }}')
BASE="http://${GF_IP}:3000"

NAME=$(curl -sf -u "${GF_USER}:${GF_PW}" \
  "${BASE}/apis/notifications.alerting.grafana.app/v1beta1/namespaces/default/receivers" \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); print(next(i["metadata"]["name"] for i in d["items"] if i["spec"]["title"] == "ntfy-warning"))')

BODY=$(python3 - "${NTFY_IP}" "${NTFY_PW}" "${TOPIC}" <<'PY'
import json, sys
ip, pw, topic = sys.argv[1], sys.argv[2], sys.argv[3]
print(json.dumps({
    "integration": {
        "uid": "ntfy-warning", "type": "webhook", "version": "v1",
        "settings": {
            "httpMethod": "POST",
            "url": f"http://{ip}/{topic}?template=grafana&markdown=true&priority=3",
            "username": "admin", "password": pw,
        },
        "disableResolveMessage": False,
    },
    "alert": {
        "labels": {"alertname": "ContactPointTest", "severity": "info"},
        "annotations": {"summary": "Scheduled Grafana contact point test"},
    },
}))
PY
)

RESP=$(curl -s -u "${GF_USER}:${GF_PW}" -X POST -H 'Content-Type: application/json' \
  --data "${BODY}" "${BASE}/apis/notifications.alerting.grafana.app/v1beta1/namespaces/default/receivers/${NAME}/test" || true)

case "${RESP}" in
  *'"status":"success"'*) exit 0 ;;
esac

curl -s -u "${NTFY_PW}" \
  -H 'Title: Grafana contact point test FAILED' \
  -H 'Priority: 5' \
  -H 'Tags: rotating_light,grafana' \
  --data "${RESP:-no response}" \
  "http://${NTFY_IP}/${TOPIC}" >/dev/null || true
echo "contact point test failed: ${RESP}" >&2
exit 1
