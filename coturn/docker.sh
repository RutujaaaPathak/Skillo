#!/bin/sh
# Starts the relay inside Docker. The settings are turnserver.conf.example with
# the CHANGE lines filled in from .env, and the certificate is the one Caddy
# already keeps for the site. Steps: README.md in this folder.
set -eu
umask 077

: "${TURN_SECRET:?Put a TURN_SECRET in .env, see coturn/README.md}"
host=${SITE_URL#*://}
host=${host%%[:/]*}
private=$(ip route get 1.1.1.1 | sed -n 's/.* src \([0-9.]*\).*/\1/p')
public=${RELAY_IP:-$(detect-external-ip)} || {
  echo "Could not find this server's public IP address. Put it in .env as RELAY_IP." >&2
  exit 1
}

conf=/tmp/turnserver.conf
crt=/tmp/relay.crt
key=/tmp/relay.key
grep -vE '^(realm|external-ip|static-auth-secret)=' /relay/turnserver.conf.example > $conf
{
  echo "realm=$host"
  echo "static-auth-secret=$TURN_SECRET"
  if [ "$public" = "$private" ]; then
    echo "external-ip=$public"
  else
    echo "external-ip=$public/$private"
    echo "allowed-peer-ip=$private"
  fi
  echo "proc-user=nobody"
  echo "proc-group=nogroup"
} >> $conf

# Not the ones under local/: browsers do not trust those.
find_cert() {
  find /certificates/caddy/certificates -name "$host.crt" ! -path '*/local/*' 2>/dev/null | head -n 1
}

# The relay runs as nobody, who may not read Caddy's own files.
copy_cert() {
  cp "$1" $crt
  cp "${1%.crt}.key" $key
  chown nobody $crt $key
}

# On the very first start Caddy may still be fetching the certificate.
found=$(find_cert)
case $SITE_URL in https://*)
  tries=0
  while [ -z "$found" ] && [ $tries -lt 24 ]; do
    sleep 5
    tries=$((tries + 1))
    found=$(find_cert)
  done ;;
esac
if [ -n "$found" ]; then
  copy_cert "$found"
  printf 'tls-listening-port=5349\ncert=%s\npkey=%s\n' $crt $key >> $conf
  echo "Relay for $host at $public, with a certificate."
else
  echo "Relay for $host at $public, without a certificate."
fi

turnserver -c $conf --log-file=stdout &
relay=$!
trap 'kill $relay 2>/dev/null; wait $relay; exit 0' TERM INT

# Caddy renews the certificate every couple of months.
while kill -0 $relay 2>/dev/null; do
  sleep 60 &
  wait $!
  latest=$(find_cert)
  [ -n "$latest" ] || continue
  if [ -z "$found" ]; then
    echo "The certificate has arrived. Restarting to use it."
    kill $relay
    wait $relay || true
    exit 1 # Docker starts it again
  fi
  if ! cmp -s "$latest" $crt; then
    copy_cert "$latest"
    kill -USR2 $relay # read it again, without ending anyone's video
    echo "Using the renewed certificate."
  fi
done
exit 1
