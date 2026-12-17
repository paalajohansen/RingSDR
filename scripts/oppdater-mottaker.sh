#!/bin/sh
# Henter ny RingSDR-kode fra GitHub rett inn i mottakeren (/opt/ringsdr) og
# legger servicefilene på plass. Kjøres av ringsdr-oppdater.timer, eller for hånd:
#
#   sudo /opt/ringsdr/scripts/oppdater-mottaker.sh          # bare når ingen ring går
#   sudo /opt/ringsdr/scripts/oppdater-mottaker.sh --nå     # uansett
#
# /opt/ringsdr må være en git-klone av https://github.com/paalajohansen/RingSDR
# (offentlig, så ingen nøkkel trengs). Se docs/oppdatering.md.
#
# Oppdaterer ikke mens en ring strømmes (ring-til-icecast.sh kjører), så
# ingen lyttere mister lyden. Spør ikke ringqso.no-API-et.
set -eu

REPO=${RINGSDR_REPO:-/opt/ringsdr}
GREN=${RINGSDR_GREN:-main}
NAA=0
[ "${1:-}" = "--nå" ] || [ "${1:-}" = "--na" ] && NAA=1

logg() { echo "ringsdr-oppdater: $*"; }

[ -d "$REPO/.git" ] || { logg "$REPO er ikke en git-klone. Se docs/oppdatering.md."; exit 1; }

if [ "$NAA" = 0 ] && pgrep -f ring-til-icecast.sh >/dev/null 2>&1; then
    logg "en ring strømmes nå, prøver igjen senere"
    exit 0
fi

cd "$REPO"
git fetch --quiet origin "$GREN"
FOR=$(git rev-parse HEAD)
ETTER=$(git rev-parse "origin/$GREN")
if [ "$FOR" = "$ETTER" ]; then
    logg "allerede oppdatert ($(git rev-parse --short HEAD))"
    exit 0
fi

git merge --quiet --ff-only "origin/$GREN"
git describe --always > VERSJON 2>/dev/null || true
ENDRET=$(git diff --name-only "$FOR" "$ETTER")
logg "oppdatert $(git rev-parse --short "$FOR") -> $(git rev-parse --short "$ETTER")"

# Servicefiler som er endret, kopieres til systemd.
OMSTART="ringsdr-power"
for f in ringsdr-power.service ringsdr-wspr.service ringsdr-oppdater.service ringsdr-oppdater.timer; do
    if echo "$ENDRET" | grep -qx "config/$f" && [ -f "config/$f" ]; then
        install -m 0644 "config/$f" "/etc/systemd/system/$f"
        logg "ny $f"
    fi
done
systemctl daemon-reload

# Start agenten på nytt hvis koden dens er endret.
if echo "$ENDRET" | grep -q '^agent/\|^config/ringsdr-power.service\|^scripts/ring-til-icecast.sh'; then
    systemctl restart ringsdr-power
    logg "startet ringsdr-power på nytt"
fi
if echo "$ENDRET" | grep -q '^agent/ringsdr/wspr.py\|^config/ringsdr-wspr.service'; then
    systemctl try-restart ringsdr-wspr
    logg "startet ringsdr-wspr på nytt"
fi
