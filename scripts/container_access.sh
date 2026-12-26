#!/usr/bin/env bash
# Tesla's containers run as uid 65532. Grant that uid read access to just the files it needs
# (ACLs), so the keys can stay mode 600 instead of world-readable.
set -euo pipefail
cd "$(dirname "$0")/.."
U=65532
setfacl -m u:$U:x . secrets
[ -d secrets/telemetry ] && setfacl -m u:$U:x secrets/telemetry && setfacl -m u:$U:r secrets/telemetry/server.key secrets/telemetry/server.crt
[ -d secrets/proxy ] && setfacl -m u:$U:x secrets/proxy && setfacl -m u:$U:r secrets/proxy/tls-key.pem secrets/proxy/tls-cert.pem
setfacl -m u:$U:r secrets/tesla-private-key.pem
