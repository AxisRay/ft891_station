#!/bin/sh
# Generate a local self-signed CA and server certificate for LAN HTTPS (required for browser microphone).
# Usage: sh deploy/generate-local-tls.sh <IP_OR_HOSTNAME> [EXTRA_IP_OR_HOST...]
# Output: ./.tls/ca.crt, ./.tls/server.crt, ./.tls/server.key (never commit ./.tls/ to git).
set -eu

if [ "$#" -lt 1 ]; then
    echo "Usage: $0 <LAN_IP_OR_HOSTNAME> [EXTRA_IP_OR_HOST...]" >&2
    exit 1
fi

OUT_DIR="${TLS_DIR:-.tls}"
mkdir -p "$OUT_DIR"
chmod 755 "$OUT_DIR"

if [ ! -f "$OUT_DIR/ca.key" ] || [ ! -f "$OUT_DIR/ca.crt" ]; then
    openssl genrsa -out "$OUT_DIR/ca.key" 2048
    chmod 600 "$OUT_DIR/ca.key"
    openssl req -x509 -new -nodes -key "$OUT_DIR/ca.key" -sha256 -days 3650 \
        -subj "/CN=FT891 Local Radio CA" \
        -out "$OUT_DIR/ca.crt"
fi

SAN="DNS:localhost,IP:127.0.0.1"
for entry in "$@"; do
    case "$entry" in
        *[!0-9.:]*)
            SAN="${SAN},DNS:${entry}"
            ;;
        *)
            SAN="${SAN},IP:${entry}"
            ;;
    esac
done

openssl genrsa -out "$OUT_DIR/server.key" 2048
chmod 600 "$OUT_DIR/server.key"
openssl req -new -key "$OUT_DIR/server.key" -subj "/CN=$1" -out "$OUT_DIR/server.csr"

cat > "$OUT_DIR/server.ext" <<EOF
authorityKeyIdentifier=keyid,issuer
basicConstraints=CA:FALSE
keyUsage=digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=${SAN}
EOF

openssl x509 -req -in "$OUT_DIR/server.csr" -CA "$OUT_DIR/ca.crt" -CAkey "$OUT_DIR/ca.key" \
    -CAcreateserial -out "$OUT_DIR/server.crt" -days 825 -sha256 -extfile "$OUT_DIR/server.ext"
rm -f "$OUT_DIR/server.csr" "$OUT_DIR/server.ext"

echo "Generated local TLS certificates in $OUT_DIR (SAN: $SAN)"
echo "Install $OUT_DIR/ca.crt on client devices to trust HTTPS."
