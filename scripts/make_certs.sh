#!/usr/bin/env bash
# Creates a private CA and the telemetry server certificate. The car trusts the CA because we
# send it in the fleet_telemetry_config, so no public certificate authority is needed.
set -euo pipefail
HOST="${1:-tesla-telemetry.pragnyalabs.com}"
DIR="${2:-secrets/telemetry}"
mkdir -p "$DIR" && chmod 700 "$DIR" && cd "$DIR"
[ -f ca.key ] || openssl ecparam -name prime256v1 -genkey -noout -out ca.key
[ -f ca.crt ] || openssl req -x509 -new -key ca.key -sha256 -days 3650 -subj "/CN=Smarana Telemetry CA" -out ca.crt
openssl ecparam -name prime256v1 -genkey -noout -out server.key
openssl req -new -key server.key -subj "/CN=$HOST" -out server.csr
printf "subjectAltName=DNS:%s\nextendedKeyUsage=serverAuth\nkeyUsage=digitalSignature\n" "$HOST" > ext.cnf
openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial -days 825 -sha256 -extfile ext.cnf -out server.crt
rm -f server.csr ext.cnf
chmod 600 ca.key server.key
echo "CA and server certificate for $HOST are in $DIR"
