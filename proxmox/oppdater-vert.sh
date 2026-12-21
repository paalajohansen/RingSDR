#!/bin/bash
# Oppdaterer Proxmox-verten selv (apt full-upgrade) en gang i uka, og starter
# den på nytt når en ny kjerne er installert. Ingenting skjer mens en
# mottaker er i bruk. Se docs/proxmox-oppdatering.md.
#
# Installere på verten (som root):
#
#   curl -fsSL https://raw.githubusercontent.com/paalajohansen/ringsdr/main/proxmox/oppdater-vert.sh \
#        -o /usr/local/sbin/ringsdr-oppdater-vert
#   chmod 755 /usr/local/sbin/ringsdr-oppdater-vert
#   ringsdr-oppdater-vert --installer
#
# Bruk for hånd:
#
#   ringsdr-oppdater-vert --sjekk   # viser hva som ville skjedd, endrer ingenting
#   ringsdr-oppdater-vert --nå      # oppdaterer nå, selv om det ikke har gått en uke
#   ringsdr-oppdater-vert --kilder  # bare: slå av enterprise, slå på pve-no-subscription
#
# Pakkekildene: RingSDR bruker den gratis pve-no-subscription-kilden, ikke
# enterprise. Skriptet slår av enterprise-kildene og legger inn
# no-subscription før hver oppdatering, også etter en ny Proxmox-versjon.
#
# «I bruk» betyr at radiod kjører i en container som går. Strømsparingen
# (ringsdr power) stopper radiod når ingen ring går, og starter den 65 min før
# neste ring. Står radiod, er det altså minst en halvtime til den trengs igjen,
# og det er god tid til oppdatering og omstart. Går radiod, prøver timeren igjen
# neste natt.
#
# Innstillinger i /etc/default/ringsdr-oppdater-vert (alle kan stå tomme):
#
#   DAGER=7          # minste antall dager mellom hver oppdatering
#   OMSTART=ja       # ja: start verten på nytt når ny kjerne er installert
#                    # nei: bare logg at omstart trengs
set -euo pipefail

DAGER=7
OMSTART=ja
# shellcheck disable=SC1091
[ -r /etc/default/ringsdr-oppdater-vert ] && . /etc/default/ringsdr-oppdater-vert

STEMPEL=/var/lib/ringsdr/vert-sist-oppdatert
LAAS=/run/ringsdr-oppdater-vert.lock
export DEBIAN_FRONTEND=noninteractive
APT_VALG=(-y -q -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold)

logg() { echo "ringsdr-oppdater-vert: $*"; }

# Container-id-er for mottakere i bruk (radiod kjører), én per linje.
i_bruk() {
    local id
    for id in $(pct list 2>/dev/null | awk 'NR > 1 && $2 == "running" {print $1}'); do
        if pct exec "$id" -- pgrep -x radiod >/dev/null 2>&1; then
            echo "$id"
        fi
    done
}

# Sant hvis verten bør startes på nytt: en nyere kjerne er installert enn den
# som kjører, eller en pakke har bedt om omstart.
trenger_omstart() {
    local nyeste
    [ -e /run/reboot-required ] && return 0
    nyeste=$(find /boot -maxdepth 1 -name 'vmlinuz-*-pve' -printf '%f\n' 2>/dev/null \
             | sed 's/^vmlinuz-//' | sort -V | tail -n 1)
    [ -n "$nyeste" ] && [ "$nyeste" != "$(uname -r)" ]
}

# Slår av enterprise-kildene (pve og ceph) og legger inn pve-no-subscription.
# Gjør ingenting hvis det allerede er slik.
bruk_community() {
    local f kode
    kode=$(. /etc/os-release && echo "$VERSION_CODENAME")
    shopt -s nullglob
    for f in /etc/apt/sources.list.d/*.sources; do
        grep -q 'enterprise\.proxmox\.com' "$f" || continue
        # deb822: legg til «Enabled: no» i hver blokk med enterprise som ikke har Enabled.
        awk 'BEGIN { RS = ""; ORS = "\n\n" }
             /enterprise\.proxmox\.com/ && !/(^|\n)Enabled:/ { $0 = $0 "\nEnabled: no" }
             { print }' "$f" > "$f.ny"
        if ! cmp -s "$f" "$f.ny"; then
            mv "$f.ny" "$f"
            logg "slo av enterprise i $f"
        else
            rm -f "$f.ny"
        fi
    done
    for f in /etc/apt/sources.list /etc/apt/sources.list.d/*.list; do
        if grep -q '^[[:space:]]*deb .*enterprise\.proxmox\.com' "$f"; then
            sed -i 's|^\([[:space:]]*deb .*enterprise\.proxmox\.com.*\)|# \1|' "$f"
            logg "slo av enterprise i $f"
        fi
    done
    if grep -hs -v '^[[:space:]]*#' /etc/apt/sources.list /etc/apt/sources.list.d/*.list \
            /etc/apt/sources.list.d/*.sources | grep -q 'pve-no-subscription'; then
        shopt -u nullglob
        return 0
    fi
    shopt -u nullglob
    if [ "$kode" = bookworm ]; then
        echo "deb http://download.proxmox.com/debian/pve bookworm pve-no-subscription" \
            > /etc/apt/sources.list.d/pve-no-subscription.list
        logg "la inn /etc/apt/sources.list.d/pve-no-subscription.list"
    else
        {
            echo "Types: deb"
            echo "URIs: http://download.proxmox.com/debian/pve"
            echo "Suites: $kode"
            echo "Components: pve-no-subscription"
            [ -e /usr/share/keyrings/proxmox-archive-keyring.gpg ] \
                && echo "Signed-By: /usr/share/keyrings/proxmox-archive-keyring.gpg"
        } > /etc/apt/sources.list.d/proxmox.sources
        logg "la inn /etc/apt/sources.list.d/proxmox.sources (pve-no-subscription, $kode)"
    fi
}

dager_siden_sist() {
    [ -e "$STEMPEL" ] || { echo 9999; return; }
    echo $(( ($(date +%s) - $(stat -c %Y "$STEMPEL")) / 86400 ))
}

installer() {
    local meg
    bruk_community
    meg=$(readlink -f "$0")
    cat > /etc/systemd/system/ringsdr-oppdater-vert.service <<EOF
# Oppdaterer Proxmox-verten. Startes av ringsdr-oppdater-vert.timer.
[Unit]
Description=RingSDR: oppdater Proxmox-verten
After=network-online.target pve-guests.service
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=$meg
EOF
    cat > /etc/systemd/system/ringsdr-oppdater-vert.timer <<'EOF'
# Prøver hver natt. Skriptet oppdaterer bare når det har gått en uke siden
# sist, og bare når ingen mottaker er i bruk.
[Unit]
Description=RingSDR: oppdater Proxmox-verten en gang i uka

[Timer]
OnCalendar=*-*-* 04:00
RandomizedDelaySec=30min
Persistent=true

[Install]
WantedBy=timers.target
EOF
    if [ ! -e /etc/default/ringsdr-oppdater-vert ]; then
        cat > /etc/default/ringsdr-oppdater-vert <<'EOF'
# Innstillinger for ringsdr-oppdater-vert. Se docs/proxmox-oppdatering.md.
DAGER=7
OMSTART=ja
EOF
    fi
    systemctl daemon-reload
    systemctl enable --now ringsdr-oppdater-vert.timer
    logg "installert. Neste forsøk:"
    systemctl list-timers ringsdr-oppdater-vert.timer --no-pager | sed -n 2p
}

MODUS=vanlig
case "${1:-}" in
    --installer) MODUS=installer ;;
    --kilder) MODUS=kilder ;;
    --sjekk) MODUS=sjekk ;;
    --nå|--na) MODUS=naa ;;
    "") ;;
    *) echo "Bruk: $0 [--installer | --sjekk | --nå | --kilder]" >&2; exit 2 ;;
esac

[ "$(id -u)" = 0 ] || { logg "må kjøres som root"; exit 1; }
command -v pveversion >/dev/null || { logg "dette er ikke en Proxmox-vert"; exit 1; }

case "$MODUS" in
    installer) installer; exit 0 ;;
    kilder) bruk_community; exit 0 ;;
esac

exec 9>"$LAAS"
flock -n 9 || { logg "kjører allerede"; exit 0; }

SIDEN=$(dager_siden_sist)
OPPTATT=$(i_bruk | paste -sd ' ')

if [ "$MODUS" = sjekk ]; then
    logg "$(pveversion)"
    logg "sist oppdatert: $( [ -e "$STEMPEL" ] && date -r "$STEMPEL" '+%F %R' || echo aldri) ($SIDEN dager siden, grense $DAGER)"
    logg "mottakere i bruk: ${OPPTATT:-ingen}"
    apt-get update -q >/dev/null 2>&1 || logg "apt-get update feilet. Står enterprise-kilden på? Kjør med --kilder."
    logg "pakker som venter: $(apt-get -s full-upgrade | grep -c '^Inst' || true)"
    trenger_omstart && logg "omstart trengs allerede nå (kjører $(uname -r))" || true
    exit 0
fi

if [ "$MODUS" = vanlig ] && [ "$SIDEN" -lt "$DAGER" ]; then
    logg "oppdatert for $SIDEN dager siden, venter til det har gått $DAGER"
    exit 0
fi

if [ -n "$OPPTATT" ]; then
    logg "mottaker i bruk (CT $OPPTATT), prøver igjen neste natt"
    exit 0
fi

logg "starter oppdatering ($(pveversion))"
bruk_community
apt-get update -q
apt-get "${APT_VALG[@]}" full-upgrade
apt-get "${APT_VALG[@]}" autoremove --purge
apt-get -q clean
mkdir -p "$(dirname "$STEMPEL")"
touch "$STEMPEL"
logg "ferdig ($(pveversion))"

if ! trenger_omstart; then
    logg "ingen omstart trengs"
    exit 0
fi

if [ "$OMSTART" != ja ]; then
    logg "ny kjerne er installert, men OMSTART=$OMSTART. Start verten på nytt selv."
    exit 0
fi

# Sjekk igjen rett før omstart, i tilfelle en ring ble startet underveis.
OPPTATT=$(i_bruk | paste -sd ' ')
if [ -n "$OPPTATT" ]; then
    logg "ny kjerne, men mottaker i bruk (CT $OPPTATT). Starter på nytt ved neste ledige natt."
    # Neste natt: stempelet fjernes, så skriptet prøver igjen og når hit.
    rm -f "$STEMPEL"
    exit 0
fi

logg "ny kjerne, starter verten på nytt om 1 min (kjører $(uname -r))"
shutdown -r +1 "RingSDR: omstart etter oppdatering"
