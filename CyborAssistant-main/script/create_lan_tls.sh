#!/usr/bin/env bash
set -euo pipefail

LAN_IP="${LAN_IP:-}"
if [[ -z "$LAN_IP" ]]; then
  printf '%s\n' 'Set LAN_IP to this host’s private IPv4 address, e.g. LAN_IP=192.168.1.109.' >&2
  exit 2
fi
python3 - "$LAN_IP" <<'PY'
import ipaddress
import sys

try:
    address = ipaddress.ip_address(sys.argv[1])
except ValueError:
    raise SystemExit("LAN_IP must be an IPv4 address")
private_ranges = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
if address.version != 4 or not any(address in network for network in private_ranges):
    raise SystemExit("Refusing to create a LAN certificate for a non-private IPv4 address")
PY

CERT_DIR="${CYBOR_LAN_CERT_DIR:-${HOME}/.local/share/cyborassistant-lan}"
for file in ca.key ca.crt server.key server.crt; do
  if [[ -e "${CERT_DIR}/${file}" ]]; then
    printf 'Refusing to overwrite existing TLS material: %s\n' "${CERT_DIR}/${file}" >&2
    exit 1
  fi
done

install -d -m 700 "$CERT_DIR"
umask 077
openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "${CERT_DIR}/ca.key"
openssl req -x509 -new -sha256 -days 3650 \
  -key "${CERT_DIR}/ca.key" \
  -subj "/CN=CyborAssistant-LAN-Root" \
  -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
  -addext "keyUsage=critical,keyCertSign,cRLSign" \
  -addext "subjectKeyIdentifier=hash" \
  -out "${CERT_DIR}/ca.crt"

openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "${CERT_DIR}/server.key"
openssl req -new -key "${CERT_DIR}/server.key" \
  -subj "/CN=${LAN_IP}" -out "${CERT_DIR}/server.csr"
printf 'basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\nsubjectAltName=IP:%s\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n' \
  "$LAN_IP" > "${CERT_DIR}/server.ext"
openssl x509 -req -sha256 -days 825 \
  -in "${CERT_DIR}/server.csr" \
  -CA "${CERT_DIR}/ca.crt" -CAkey "${CERT_DIR}/ca.key" -CAcreateserial \
  -extfile "${CERT_DIR}/server.ext" \
  -out "${CERT_DIR}/server.crt"
openssl verify -CAfile "${CERT_DIR}/ca.crt" "${CERT_DIR}/server.crt"
rm -f "${CERT_DIR}/server.csr" "${CERT_DIR}/ca.srl"
chmod 600 "${CERT_DIR}/ca.key" "${CERT_DIR}/server.key" "${CERT_DIR}/server.ext"
chmod 644 "${CERT_DIR}/ca.crt" "${CERT_DIR}/server.crt"
printf 'LAN TLS certificate ready for https://%s; private keys stay in %s\n' "$LAN_IP" "$CERT_DIR"
printf 'Install the public CA certificate on each client device: %s/ca.crt\n' "$CERT_DIR"
