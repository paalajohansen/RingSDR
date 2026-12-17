#!/bin/bash
# Setter kallesignal, lokator og Icecast for en RingSDR-mottakerstasjon, og
# starter tjenestene på nytt. Kjøres inne i mottakeren (containeren) som root.
# proxmox/ny-stasjon.sh bruker den når stasjonen lages, og den kan kjøres
# igjen senere for å endre noe. Se docs/ny-stasjon.md.
#
#   /opt/ringsdr/scripts/sett-stasjon.sh --kallesignal LA1ABC --lokator JP40oh
#   echo "<passord>" | /opt/ringsdr/scripts/sett-stasjon.sh --passord-stdin
#
#   --kallesignal K     kallesignalet. Brukes på wsprnet og som navn på strømmen
#                       (3686-la1abc.mp3), så mikseren kan velge mellom stasjonene
#   --lokator L         Maidenhead-lokator, 6 tegn er best (JP40oh)
#   --passord-stdin     les source-passordet til Icecast fra første linje på stdin
#                       (står da ikke i prosesslista eller i shell-historikken)
#   --icecast VERT:PORT standard sdr.ringqso.no:443 (med TLS)
#   --uten-tls          send uten TLS (bare for en lokal Icecast)
#
# Det som ikke oppgis, beholdes fra /etc/ringsdr/.
set -euo pipefail

KALLESIGNAL=""
LOKATOR=""
PASSORD=""
LES_PASSORD=0
ICECAST=""
TLS=""

while [ $# -gt 0 ]; do
    case "$1" in
        --kallesignal) KALLESIGNAL=${2:?}; shift 2 ;;
        --lokator) LOKATOR=${2:?}; shift 2 ;;
        --passord-stdin) LES_PASSORD=1; shift ;;
        --icecast) ICECAST=${2:?}; shift 2 ;;
        --uten-tls) TLS=0; shift ;;
        -h|--help) sed -n '2,19p' "$0"; exit 0 ;;
        *) echo "Ukjent valg: $1" >&2; exit 2 ;;
    esac
done

feil() { echo "FEIL: $*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || feil "må kjøres som root"

WSPR_ENV=/etc/ringsdr/wspr.env
ICE_ENV=/etc/ringsdr/icecast.env
RADIOD_KONF=/etc/radio/radiod@ringsdr-hf.conf
install -d -m 0755 /etc/ringsdr

# Gamle verdier, så det som ikke oppgis, blir stående.
hent() { [ -f "$1" ] && sed -n "s/^$2=//p" "$1" | tail -n1 || true; }
[ -n "$KALLESIGNAL" ] || KALLESIGNAL=$(hent "$WSPR_ENV" RINGSDR_CALL)
[ -n "$LOKATOR" ] || LOKATOR=$(hent "$WSPR_ENV" RINGSDR_GRID)
if [ "$LES_PASSORD" = 1 ]; then
    IFS= read -r PASSORD || true
else
    PASSORD=$(hent "$ICE_ENV" ICECAST_PASSORD)
fi
[ -n "$ICECAST" ] || ICECAST=$(hent "$ICE_ENV" ICECAST_URL)
[ -n "$ICECAST" ] || ICECAST=sdr.ringqso.no:443
[ -n "$TLS" ] || TLS=$(hent "$ICE_ENV" ICECAST_TLS)
[ -n "$TLS" ] || TLS=1

[ -n "$KALLESIGNAL" ] || feil "mangler --kallesignal"
[ -n "$LOKATOR" ] || feil "mangler --lokator"
[[ "$KALLESIGNAL" =~ ^[A-Za-z0-9/]{3,12}$ ]] || feil "kallesignalet ser ikke riktig ut: '$KALLESIGNAL'"
[[ "$LOKATOR" =~ ^[A-Ra-r]{2}[0-9]{2}([A-Xa-x]{2})?$ ]] || feil "lokatoren må ha 4 eller 6 tegn, som JP40 eller JP40oh: '$LOKATOR'"
[[ "$ICECAST" =~ ^[A-Za-z0-9.-]+:[0-9]+$ ]] || feil "--icecast må være vert:port, som sdr.ringqso.no:443"
case "$PASSORD" in *[[:space:]\'\"\\\$\`]*) feil "passordet kan ikke ha mellomrom, anførselstegn, \\, \$ eller \`" ;; esac

KALLESIGNAL=${KALLESIGNAL^^}
# Lokator skrives som JP40oh: store bokstaver først, små til slutt.
FELT=${LOKATOR:0:2}; RUTE=${LOKATOR:4:2}
LOKATOR="${FELT^^}${LOKATOR:2:2}${RUTE,,}"

# WSPR-opplasting til wsprnet.
printf 'RINGSDR_CALL=%s\nRINGSDR_GRID=%s\n' "$KALLESIGNAL" "$LOKATOR" > "$WSPR_ENV"

# Strømmen til Icecast. RINGSDR_MOTTAKER gir 3686-<kallesignal>.mp3 med
# tidskode, og mikseren på NAS-en lager 3686.mp3 (docs/mikser.md).
umask 077
{
    echo "# Skrevet av scripts/sett-stasjon.sh $(date +%F)"
    echo "ICECAST_URL=$ICECAST"
    echo "ICECAST_TLS=$TLS"
    [ -n "$PASSORD" ] && echo "ICECAST_PASSORD=$PASSORD"
    echo "RINGSDR_MOTTAKER=$KALLESIGNAL"
} > "$ICE_ENV.ny"
mv "$ICE_ENV.ny" "$ICE_ENV"
chmod 0600 "$ICE_ENV"
umask 022

# Navnet radiod viser i control og andre verktøy.
if [ -f "$RADIOD_KONF" ]; then
    sed -i "s|^description = .*|description = \"RingSDR $KALLESIGNAL $LOKATOR\"|" "$RADIOD_KONF"
fi

systemctl restart ringsdr-power
systemctl restart ringsdr-wspr

echo "Kallesignal:  $KALLESIGNAL"
echo "Lokator:      $LOKATOR"
echo "WSPR:         lastes opp til wsprnet som $KALLESIGNAL"
TAGG=${KALLESIGNAL,,}; TAGG=${TAGG//\//_}
if [ -n "$PASSORD" ]; then
    echo "Strøm:        $ICECAST (TLS=$TLS), som <kHz>-${TAGG}.mp3"
else
    echo "Strøm:        av (mangler Icecast-passord). Kjør igjen med --passord-stdin når du har det."
fi
