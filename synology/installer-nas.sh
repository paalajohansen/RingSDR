#!/bin/bash
# Installerer eller oppdaterer RingSDR-sentralen på en Synology-NAS:
# Icecast, mikseren, sertifikat (acme.sh hos Domeneshop) og TLS-proxyen.
# Trinn-for-trinn-guide: docs/nas.md.
#
# Kjør på NAS-en over SSH (samme kommando for ny NAS, gjenoppretting og
# oppdatering):
#
#   curl -fsSL https://raw.githubusercontent.com/paalajohansen/ringsdr/main/synology/installer-nas.sh -o installer-nas.sh
#   sudo bash installer-nas.sh
#
# Alt som ikke står i git, ligger i én mappe (standard /volume1/docker/ringsdr):
#
#   ringsdr-nas.env   passord, domene og Domeneshop-nøkkel. TA VARE PÅ DENNE.
#   acme/ certs/      sertifikatet (lages på nytt om det mangler)
#   kode/             koden fra GitHub, byttes ut hver gang skriptet kjøres
#   kode.forrige/     forrige utgave, for å rulle tilbake
#
# Valg (miljøvariabler):
#   RINGSDR_MAPPE=/volume1/docker/ringsdr   hvor alt legges
#   RINGSDR_GREN=main                       hvilken gren som hentes fra GitHub
#   RINGSDR_FRA=/volume1/docker/icecast-ringsdr
#                                           gammel installasjon å hente passord
#                                           og sertifikat fra (første gang)
set -euo pipefail

REPO=${RINGSDR_REPO:-paalajohansen/ringsdr}
GREN=${RINGSDR_GREN:-main}
MAPPE=${RINGSDR_MAPPE:-/volume1/docker/ringsdr}
GAMMEL=${RINGSDR_FRA:-/volume1/docker/icecast-ringsdr}
HEMMELIG="$MAPPE/ringsdr-nas.env"
PROSJEKT=ringsdr
CONTAINERE="ringsdr-icecast ringsdr-mikser ringsdr-acme ringsdr-proxy"

si()   { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
feil() { printf '\n\033[31mFEIL: %s\033[0m\n' "$*" >&2; exit 1; }
spor() {  # spor "Spørsmål" standardsvar  -> svaret på stdout
    local svar
    read -r -p "$1${2:+ [$2]}: " svar </dev/tty
    printf '%s' "${svar:-${2:-}}"
}
ja() {  # ja "Spørsmål?"  -> sann hvis svaret er j/ja/y
    local svar
    read -r -p "$1 [j/N]: " svar </dev/tty
    case "$svar" in [jJyY]*) return 0 ;; *) return 1 ;; esac
}
nytt_passord() { openssl rand -base64 33 | tr -dc 'A-Za-z0-9' | cut -c1-32; }
# Verdier går inn i icecast.xml og en env-fil, så noen tegn er ikke lov.
gyldig() { [[ -n "$1" && "$1" =~ ^[A-Za-z0-9._~@%+=:,/-]+$ ]]; }
hent() {  # hent NØKKEL fil  -> verdien, uten å kjøre fila som skall
    sed -n "s/^$1=//p" "$2" | tail -n1 | tr -d '\r'
}

# --- Forutsetninger --------------------------------------------------------
[ "$(id -u)" = 0 ] || feil "Kjør med sudo: sudo bash $0"
export PATH="/usr/local/bin:/usr/local/sbin:$PATH"   # docker på DSM
command -v docker >/dev/null || feil "Fant ikke docker. Installer Container Manager i Pakkesenter først."
if docker compose version >/dev/null 2>&1; then
    COMPOSE=(docker compose)
elif command -v docker-compose >/dev/null; then
    COMPOSE=(docker-compose)
else
    feil "Fant verken 'docker compose' eller 'docker-compose'."
fi
for p in curl tar openssl sed; do
    command -v "$p" >/dev/null || feil "Mangler $p"
done
docker info >/dev/null 2>&1 || feil "Docker svarer ikke. Er Container Manager startet?"

mkdir -p "$MAPPE"
cd "$MAPPE"
umask 077

# --- Hemmelighetene (ringsdr-nas.env) --------------------------------------
lag_hemmelig() {
    si "Første gang i $MAPPE"
    local domene token secret kilde relay admin innlimt

    # 1) Sikkerhetskopi limt inn
    echo "Har du ringsdr-nas.env fra en sikkerhetskopi (passordbehandler)?"
    echo "Lim inn hele innholdet nå og avslutt med en tom linje."
    echo "Har du ikke det, trykker du bare Enter."
    innlimt=""
    while IFS= read -r linje </dev/tty; do
        [ -z "$linje" ] && break
        innlimt+="$linje"$'\n'
    done
    if [ -n "$innlimt" ]; then
        printf '%s' "$innlimt" | tr -d '\r' > "$HEMMELIG.ny"
        for k in DOMENE DOMENESHOP_Token DOMENESHOP_Secret ICECAST_KILDEPASSORD ICECAST_RELAYPASSORD ICECAST_ADMINPASSORD; do
            gyldig "$(hent "$k" "$HEMMELIG.ny")" || { rm -f "$HEMMELIG.ny"; feil "$k mangler eller har ugyldige tegn i det du limte inn"; }
        done
        mv "$HEMMELIG.ny" "$HEMMELIG"
        return
    fi

    # 2) Gammel installasjon på samme NAS (før dette skriptet fantes)
    if [ -f "$GAMMEL/icecast.xml" ] && ja "Fant en eldre installasjon i $GAMMEL. Bruke passordene og sertifikatet derfra?"; then
        kilde=$(sed -n 's:.*<source-password>\(.*\)</source-password>.*:\1:p' "$GAMMEL/icecast.xml")
        relay=$(sed -n 's:.*<relay-password>\(.*\)</relay-password>.*:\1:p' "$GAMMEL/icecast.xml")
        admin=$(sed -n 's:.*<admin-password>\(.*\)</admin-password>.*:\1:p' "$GAMMEL/icecast.xml")
        domene=$(sed -n 's:.*<hostname>\(.*\)</hostname>.*:\1:p' "$GAMMEL/icecast.xml")
        if [ -f "$GAMMEL/domeneshop.env" ]; then
            token=$(hent DOMENESHOP_Token "$GAMMEL/domeneshop.env")
            secret=$(hent DOMENESHOP_Secret "$GAMMEL/domeneshop.env")
        fi
        if [ -d "$GAMMEL/acme" ] && [ ! -d "$MAPPE/acme" ]; then
            cp -a "$GAMMEL/acme" "$MAPPE/acme"
        fi
    fi

    # 3) Spør om det som mangler
    echo
    domene=$(spor "Domenet lytterne og mottakerne bruker" "${domene:-sdr.ringqso.no}")
    gyldig "$domene" || feil "Ugyldig domene"
    if ! gyldig "${token:-}" || ! gyldig "${secret:-}"; then
        echo
        echo "API-nøkkel hos Domeneshop (https://domeneshop.no/admin?view=api)."
        echo "Den brukes bare til å bevise at vi eier domenet, for sertifikatet."
        token=$(spor "Domeneshop token")
        read -r -s -p "Domeneshop secret: " secret </dev/tty; echo
        gyldig "$token" && gyldig "$secret" || feil "Token eller secret er tom eller har ugyldige tegn"
    fi
    if ! gyldig "${kilde:-}"; then
        echo
        echo "Kildepassordet er det mottakerne har i ICECAST_PASSORD i /etc/ringsdr/icecast.env."
        echo "Skriv det inn hvis det finnes mottakere fra før, ellers trykk Enter for et nytt."
        read -r -s -p "Kildepassord: " kilde </dev/tty; echo
        kilde=${kilde:-$(nytt_passord)}
        gyldig "$kilde" || feil "Kildepassordet har ugyldige tegn (bruk bokstaver og tall)"
    fi
    gyldig "${relay:-}" || relay=$(nytt_passord)
    gyldig "${admin:-}" || admin=$(nytt_passord)

    cat > "$HEMMELIG" <<EOF
# RingSDR på NAS. Laget $(date '+%Y-%m-%d %H:%M') av synology/installer-nas.sh.
# TA VARE PÅ HELE DENNE FILA (for eksempel i en passordbehandler). Med den
# kan en ny NAS settes opp uten å endre noe på mottakerne.
DOMENE=$domene
DOMENESHOP_Token=$token
DOMENESHOP_Secret=$secret
ICECAST_KILDEPASSORD=$kilde
ICECAST_RELAYPASSORD=$relay
ICECAST_ADMINPASSORD=$admin
EOF
    VIS_HEMMELIG=1
}

VIS_HEMMELIG=0
if [ -f "$HEMMELIG" ]; then
    si "Bruker $HEMMELIG"
else
    lag_hemmelig
fi
chmod 600 "$HEMMELIG"
DOMENE=$(hent DOMENE "$HEMMELIG")
for k in DOMENE DOMENESHOP_Token DOMENESHOP_Secret ICECAST_KILDEPASSORD ICECAST_RELAYPASSORD ICECAST_ADMINPASSORD; do
    gyldig "$(hent "$k" "$HEMMELIG")" || feil "$k mangler eller har ugyldige tegn i $HEMMELIG"
done

# --- Koden fra GitHub ------------------------------------------------------
si "Henter $REPO ($GREN) fra GitHub"
rm -rf kode.ny
mkdir kode.ny
curl -fsSL "https://codeload.github.com/$REPO/tar.gz/refs/heads/$GREN" \
    | tar -xz --strip-components=1 -C kode.ny
[ -f kode.ny/synology/docker-compose.yml ] || feil "Nedlastingen mangler synology/docker-compose.yml"

# icecast.xml med passordene og domenet. Malen i git har ENDRE-MEG-*.
sed -e "s|ENDRE-MEG-source-password|$(hent ICECAST_KILDEPASSORD "$HEMMELIG")|" \
    -e "s|ENDRE-MEG-relay-password|$(hent ICECAST_RELAYPASSORD "$HEMMELIG")|" \
    -e "s|ENDRE-MEG-admin-password|$(hent ICECAST_ADMINPASSORD "$HEMMELIG")|" \
    -e "s|<hostname>[^<]*</hostname>|<hostname>$DOMENE</hostname>|" \
    kode.ny/synology/icecast.xml > kode.ny/synology/icecast.xml.ny
grep -q "ENDRE-MEG-[a-z]" kode.ny/synology/icecast.xml.ny && feil "icecast.xml har fortsatt ENDRE-MEG-*"
mv kode.ny/synology/icecast.xml.ny kode.ny/synology/icecast.xml
chmod 600 kode.ny/synology/icecast.xml

# Det som skal overleve en oppdatering, ligger utenfor kode/ og lenkes inn.
mkdir -p acme certs
ln -sfn ../../acme kode.ny/synology/acme
ln -sfn ../../certs kode.ny/synology/certs
ln -sfn ../../ringsdr-nas.env kode.ny/synology/domeneshop.env

# Synology setter ACL-er under /volume1/docker. Icecast svarer 404 på filer
# med ACL etter changeowner, så alt som vises på nettet får vanlige 644.
chmod -R u=rwX,go=rX kode.ny
chmod 600 kode.ny/synology/icecast.xml
if command -v synoacltool >/dev/null; then
    find kode.ny -exec synoacltool -del {} \; >/dev/null 2>&1 || true
fi

# Bytt inn den nye koden, og ta vare på den forrige.
rm -rf kode.forrige
[ -d kode ] && mv kode kode.forrige
mv kode.ny kode

# --- Containere fra en eldre installasjon ----------------------------------
gamle=""
for c in $CONTAINERE; do
    p=$(docker inspect -f '{{ index .Config.Labels "com.docker.compose.project" }}' "$c" 2>/dev/null || true)
    if docker inspect "$c" >/dev/null 2>&1 && [ "$p" != "$PROSJEKT" ]; then
        gamle="$gamle $c"
    fi
done
if [ -n "$gamle" ]; then
    si "Disse containerne kommer fra en eldre installasjon:$gamle"
    ja "Stoppe og fjerne dem, så de nye kan starte? (strømmene faller ut noen sekunder)" \
        || feil "Avbrutt. Ingenting er startet."
    # shellcheck disable=SC2086
    docker rm -f $gamle >/dev/null
fi

# --- Start ------------------------------------------------------------------
si "Bygger og starter (første gang tar det noen minutter)"
cd "$MAPPE/kode/synology"
# --force-recreate: containerne monterer filer fra kode/, og en container som
# ikke lages på nytt, ville fortsatt brukt den gamle utgaven (nå kode.forrige).
"${COMPOSE[@]}" -p "$PROSJEKT" up -d --build --force-recreate --remove-orphans

si "Sjekker"
ok=1
for i in $(seq 1 30); do
    curl -fs http://127.0.0.1:8000/status-json.xsl >/dev/null && break
    sleep 2
done
if curl -fs http://127.0.0.1:8000/status-json.xsl >/dev/null; then
    echo "Icecast svarer på http://$(hostname):8000/"
else
    echo "Icecast svarer IKKE på port 8000. Se: sudo docker logs ringsdr-icecast"; ok=0
fi
if [ -s "$MAPPE/certs/fullchain.pem" ]; then
    echo "Sertifikatet ligger klart."
else
    echo "Sertifikatet er ikke klart ennå (det tar 1–3 minutter første gang)."
    echo "Følg med: sudo docker logs -f ringsdr-acme"
fi
docker ps --filter "label=com.docker.compose.project=$PROSJEKT" --format '  {{.Names}}: {{.Status}}'

if [ "$VIS_HEMMELIG" = 1 ]; then
    si "TA VARE PÅ DETTE"
    echo "Kopier alt mellom strekene inn i passordbehandleren din. Det er alt som"
    echo "trengs for å sette opp en ny NAS uten å endre noe på mottakerne."
    echo "-----------------------------------------------------------------------"
    grep -v '^#' "$HEMMELIG"
    echo "-----------------------------------------------------------------------"
    echo "(Fila ligger i $HEMMELIG. Vis den igjen med: sudo cat $HEMMELIG)"
fi

si "Ferdig"
cat <<EOF
Lytteside:   https://$DOMENE/lytt.html
Status:      https://$DOMENE/status/ringsdr-status.json
Mottakerne:  ICECAST_URL=$DOMENE:443  ICECAST_TLS=1  ICECAST_PASSORD=<ICECAST_KILDEPASSORD>
Ruteren må sende ekstern TCP 443 til denne NAS-en sin port 8443.
Oppdatere senere: kjør samme kommando igjen.
EOF
[ "$ok" = 1 ]
