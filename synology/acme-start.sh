#!/bin/sh
# Henter sertifikat for sdr.ringqso.no med DNS-utfordringen hos Domeneshop
# (DOMENESHOP_Token og DOMENESHOP_Secret fra domeneshop.env), legger det i
# /certs og fornyer det automatisk med cron.
set -e
DOMENE=${DOMENE:-sdr.ringqso.no}

acme.sh --set-default-ca --server letsencrypt
if [ ! -s "/acme.sh/${DOMENE}_ecc/fullchain.cer" ]; then
    acme.sh --issue --dns dns_domeneshop -d "$DOMENE" --keylength ec-384
fi
acme.sh --install-cert -d "$DOMENE" --ecc \
    --fullchain-file /certs/fullchain.pem --key-file /certs/key.pem
chmod 644 /certs/fullchain.pem
chmod 600 /certs/key.pem

# Fornyelse: sjekk hver dag. acme.sh fornyer når det er under 30 dager igjen
# og kopierer da til /certs (install-cert over er husket).
while true; do
    sleep 86400
    acme.sh --cron || true
done
