#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)/app/icon"
source "$ROOT/../../scripts/icon/loadEnv.sh"
: "${LAN_IP:?Set LAN_IP to this host’s private IPv4 address}"

python3 - "$LAN_IP" <<'PY'
import ipaddress
import sys

try:
    address = ipaddress.ip_address(sys.argv[1])
except ValueError:
    raise SystemExit("LAN_IP must be an IPv4 address")
private_ranges = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
if address.version != 4 or not any(address in network for network in private_ranges):
    raise SystemExit("Refusing to bind the LAN preview to a non-private IPv4 address")
PY

LAN_PORT="${LAN_PORT:-18766}"
if [[ ! "$LAN_PORT" =~ ^[0-9]+$ ]] || (( LAN_PORT < 1024 || LAN_PORT > 65535 )); then
  printf '%s\n' 'LAN_PORT must be between 1024 and 65535.' >&2
  exit 2
fi

CERT_DIR="${CYBOR_LAN_CERT_DIR:-${HOME}/.local/share/cyborassistant-lan}"
PYTHON="${WEB_PYTHON:-${S2S_PYTHON:-${ROOT}/../.venv/bin/python}}"
for file in server.crt server.key; do
  if [[ ! -r "${CERT_DIR}/${file}" ]]; then
    printf 'Missing LAN TLS file: %s (run scripts/icon/createLanTls.sh first)\n' "${CERT_DIR}/${file}" >&2
    exit 2
  fi
done
if [[ ! -x "$PYTHON" ]]; then
  printf 'Missing project Python environment: %s\n' "$PYTHON" >&2
  exit 2
fi

export AMY_USER="${AMY_USER:-Shaun}"
exec "$PYTHON" -m uvicorn \
  --app-dir "${ROOT}/.." backend.main:app \
  --host "$LAN_IP" --port "$LAN_PORT" \
  --ssl-certfile "${CERT_DIR}/server.crt" \
  --ssl-keyfile "${CERT_DIR}/server.key"
