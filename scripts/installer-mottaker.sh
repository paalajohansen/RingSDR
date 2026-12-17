#!/bin/bash
# Installerer en RingSDR-mottaker på Debian 13 (trixie): ka9q-radio med RX-888,
# wsprd, WSPR-opplasting, strømsparing og eventuelt en lokal Icecast.
# Brukes av Proxmox-malen (proxmox/lag-mal.sh), men virker like godt på en
# vanlig Debian-maskin. Se docs/proxmox.md.
#
#   sudo scripts/installer-mottaker.sh [valg]
#
#   --kallesignal <KALLESIGNAL> --lokator <LOKATOR>
#                    skriv /etc/ringsdr/wspr.env og start opplasting til wsprnet
#   --kilde          bygg ka9q-radio fra kildekoden i stedet for apt-pakkene
#   --uten-icecast   ikke installer Icecast på maskinen
#   --fftw-wisdom    lag FFTW-wisdom for RX-888 på 64,8 MHz (tar timer, se docs/proxmox.md)
#   --ikke-start     installer og enable tjenestene, men ikke start dem (brukes i malen)
#   --lxc            installer for en LXC-container uansett hva systemd-detect-virt
#                    sier (brukes når den ferdige containeren bygges i en chroot,
#                    se proxmox/bygg-lxc-mal.sh)
#
# Skriptet kan kjøres på nytt. Det kopierer repoet til /opt/ringsdr hvis det
# ikke allerede ligger der, og overskriver RingSDR sine egne oppsettfiler.
set -euo pipefail

KALLESIGNAL=""
LOKATOR=""
KILDE=0
ICECAST=1
WISDOM=0
START=1
TVING_LXC=0

while [ $# -gt 0 ]; do
    case "$1" in
        --kallesignal) KALLESIGNAL=${2:?}; shift 2 ;;
        --lokator) LOKATOR=${2:?}; shift 2 ;;
        --kilde) KILDE=1; shift ;;
        --uten-icecast) ICECAST=0; shift ;;
        --fftw-wisdom) WISDOM=1; shift ;;
        --ikke-start) START=0; shift ;;
        --lxc) TVING_LXC=1; shift ;;
        -h|--help) sed -n '2,23p' "$0"; exit 0 ;;
        *) echo "Ukjent valg: $1" >&2; exit 2 ;;
    esac
done

logg() { printf '\n==> %s\n' "$*"; }
feil() { echo "FEIL: $*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || feil "må kjøres som root (sudo)"

# VM eller container? I en chroot (når den ferdige containeren bygges) svarer
# systemd-detect-virt for maskinen utenfor, så da bestemmer --lxc.
if [ "$TVING_LXC" = 1 ]; then
    ER_VM=0; ER_CT=1
else
    ER_VM=0; ER_CT=0
    systemd-detect-virt --vm -q && ER_VM=1
    systemd-detect-virt --container -q && ER_CT=1
fi
. /etc/os-release
[ "${ID:-}" = debian ] || feil "laget for Debian, fant ${PRETTY_NAME:-ukjent}"
[ "${VERSION_CODENAME:-}" = trixie ] || echo "Advarsel: testet mot Debian 13 (trixie), dette er ${VERSION_CODENAME:-ukjent}" >&2

if [ -n "$KALLESIGNAL$LOKATOR" ]; then
    [[ "$KALLESIGNAL" =~ ^[A-Za-z0-9/]{3,12}$ ]] || feil "kallesignalet ser ikke riktig ut: '$KALLESIGNAL'"
    [[ "$LOKATOR" =~ ^[A-Ra-r]{2}[0-9]{2}([A-Xa-x]{2})?$ ]] || feil "lokatoren må ha 4 eller 6 tegn, som AB12 eller AB12cd: '$LOKATOR'"
fi

KILDEMAPPE=$(cd "$(dirname "$0")/.." && pwd)
MAL=/opt/ringsdr
KONF=/etc/radio
RADIOD=radiod@ringsdr-hf
KA9Q_NOKKEL_URL=https://raw.githubusercontent.com/ka9q/ka9q-radio/main/ka9q-radio.asc
KA9Q_NOKKEL_FPR=567FB55328E9BA2A0AB10C27738537750955E56D
export DEBIAN_FRONTEND=noninteractive
APT=(apt-get -y -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold)

# ---------------------------------------------------------------- repoet
if [ "$KILDEMAPPE" != "$MAL" ]; then
    logg "Kopierer repoet til $MAL"
    install -d "$MAL"
    # Bare filene i repoet, ikke .git eller __pycache__.
    tar -C "$KILDEMAPPE" --exclude=.git --exclude=__pycache__ -cf - . | tar -C "$MAL" -xf -
fi

# ---------------------------------------------------------------- grunnpakker
logg "Installerer grunnpakker"
"${APT[@]}" update
"${APT[@]}" install --no-install-recommends \
    ca-certificates curl gnupg chrony avahi-daemon avahi-utils libnss-mdns \
    python3 ffmpeg usbutils logrotate libfftw3-bin git
if [ "$ER_VM" = 1 ]; then
    "${APT[@]}" install --no-install-recommends qemu-guest-agent
fi

# Debian sine cloud-image har «cloud»-kjernen, og den har ikke USB-drivere
# (ingen xhci_pci). Uten dem ser ikke VM-en RX-888 på USB3-kontrolleren den
# får med PCIe-passthrough. Bytt til den vanlige kjernen. Den nye kjernen
# brukes fra neste oppstart (malen startes jo på nytt som klon).
if dpkg-query -W -f='${Status}\n' linux-image-cloud-amd64 2>/dev/null | grep '^install ok installed' >/dev/null; then
    logg "Bytter fra cloud-kjernen til den vanlige kjernen (USB-drivere)"
    "${APT[@]}" install linux-image-amd64
    # Den kjørende kjernen spør om den virkelig skal fjernes, og standardsvaret
    # er nei. Svar på forhånd. Lykkes det ikke, fjernes den ved første oppstart
    # av klonen (ringsdr-forste-oppstart.service), da med den vanlige kjernen.
    echo "linux-image-$(uname -r) linux-image-$(uname -r)/prerm/removing-running-kernel-$(uname -r) boolean false" \
        | debconf-set-selections || true
    "${APT[@]}" purge 'linux-image-cloud-amd64' 'linux-image-*-cloud-amd64' \
        || echo "Advarsel: fikk ikke fjernet cloud-kjernen nå, den fjernes ved første oppstart" >&2
    "${APT[@]}" autoremove --purge || true
    update-grub || true
fi

# wsprd fra WSJT-X. jt-decoded (ka9q-radio) kaller `wsprd` fra PATH.
# --no-install-recommends holder unna det meste av skrivebordet, men
# Qt-bibliotekene følger med fordi pakken lenker mot dem.
logg "Installerer wsprd (wsjtx)"
"${APT[@]}" install --no-install-recommends wsjtx
command -v wsprd >/dev/null || feil "fant ikke wsprd etter at wsjtx er installert"

# ---------------------------------------------------------------- ka9q-radio
# Oppsettet vårt legges på plass FØR pakkene, så pakken ikke lager sitt eget
# radiod-oppsett og starter det (postinst hopper over alt når det finnes en
# radiod@*.conf i /etc/radio).
install -d "$KONF"
install -m 0644 "$MAL/config/radiod@ringsdr-hf.conf" "$KONF/radiod@ringsdr-hf.conf"

ka9q_apt() {
    logg "Installerer ka9q-radio fra ka9q.net/debian"
    local tmp
    tmp=$(mktemp)
    # Funksjonen kalles i en if, og da gjelder ikke set -e. Derfor || return 1.
    curl -fsSL "$KA9Q_NOKKEL_URL" -o "$tmp" || return 1
    local fpr
    fpr=$(gpg --show-keys --with-colons "$tmp" | awk -F: '$1=="fpr"{print $10; exit}')
    if [ "$fpr" != "$KA9Q_NOKKEL_FPR" ]; then
        rm -f "$tmp"
        echo "Signeringsnøkkelen til ka9q-radio har uventet fingeravtrykk ($fpr)" >&2
        return 1
    fi
    install -m 0644 "$tmp" /usr/share/keyrings/ka9q-radio.asc || return 1
    rm -f "$tmp"
    echo "deb [signed-by=/usr/share/keyrings/ka9q-radio.asc arch=amd64] http://www.ka9q.net/debian trixie main" \
        > /etc/apt/sources.list.d/ka9q-radio.list || return 1
    echo "ka9q-radio ka9q-radio/configure_now boolean false" | debconf-set-selections || return 1
    "${APT[@]}" update || return 1
    "${APT[@]}" install ka9q-radio ka9q-radio-rx888 ka9q-radio-tools ka9q-radio-control ka9q-radio-ft || return 1
}

ka9q_kilde() {
    logg "Bygger ka9q-radio fra kildekoden (bare RX-888-driveren)"
    "${APT[@]}" install --no-install-recommends git build-essential make gcc pkg-config \
        libbsd-dev libfftw3-dev libopus-dev libiniparser-dev libncurses-dev \
        libusb-1.0-0-dev portaudio19-dev libasound2-dev libsamplerate0-dev libogg-dev \
        libcsv-dev libavahi-client-dev rsync
    local src=/usr/local/src/ka9q-radio
    if [ -d "$src/.git" ]; then
        git -C "$src" pull --ff-only
    else
        git clone https://github.com/ka9q/ka9q-radio.git "$src"
    fi
    # NATIVE=0: ikke -march=native, så malen virker selv om VM-en flyttes til en annen CPU.
    local valg=(NATIVE=0 ENABLE_AIRSPY=0 ENABLE_AIRSPYHF=0 ENABLE_BLADERF=0 ENABLE_FOBOS=0
                ENABLE_FUNCUBE=0 ENABLE_HACKRF=0 ENABLE_HYDRASDR=0 ENABLE_RTLSDR=0
                ENABLE_SDRPLAY=0 ENABLE_SIG_GEN=0 ENABLE_SOAPY=0 ENABLE_RX888=1)
    make -C "$src" -j"$(nproc)" "${valg[@]}"
    make -C "$src" install "${valg[@]}"
    systemctl daemon-reload
}

if [ "$KILDE" = 1 ]; then
    ka9q_kilde
elif ! ka9q_apt; then
    echo "apt-pakkene til ka9q-radio feilet, bygger fra kildekoden i stedet" >&2
    rm -f /etc/apt/sources.list.d/ka9q-radio.list
    "${APT[@]}" update
    ka9q_kilde
fi

command -v radiod >/dev/null || feil "radiod ble ikke installert"
command -v jt-decoded >/dev/null || feil "jt-decoded (WSPR-dekoderen i ka9q-radio) ble ikke installert"
getent passwd radio >/dev/null || feil "brukeren radio finnes ikke etter installasjonen"

# ---------------------------------------------------------------- oppsett
logg "Legger på plass RingSDR-oppsettet"
install -m 0644 "$MAL/config/wspr-decode.conf" "$KONF/wspr-decode.conf"
install -d -o radio -g radio -m 0775 /var/lib/ka9q-radio/wspr
install -m 0644 "$MAL/config/ringsdr-wspr.rotate" /etc/logrotate.d/ringsdr-wspr
install -m 0644 "$MAL/config/ringsdr-power.service" /etc/systemd/system/ringsdr-power.service
install -m 0644 "$MAL/config/ringsdr-wspr.service" /etc/systemd/system/ringsdr-wspr.service
install -m 0644 "$MAL/config/ringsdr-oppdater.service" /etc/systemd/system/ringsdr-oppdater.service
install -m 0644 "$MAL/config/ringsdr-oppdater.timer" /etc/systemd/system/ringsdr-oppdater.timer
install -d -m 0755 /etc/ringsdr

if [ -n "$KALLESIGNAL" ]; then
    printf 'RINGSDR_CALL=%s\nRINGSDR_GRID=%s\n' "${KALLESIGNAL^^}" "$LOKATOR" > /etc/ringsdr/wspr.env
    # Beskrivelsen vises i control og på wsprdaemon-lignende oversikter.
    sed -i "s|^description = .*|description = \"RingSDR ${KALLESIGNAL^^} $LOKATOR\"|" "$KONF/radiod@ringsdr-hf.conf"
fi

# I en LXC-container kjører ikke udev, så fastvaren må lastes av radiod-tjenesten selv.
if [ "$ER_CT" = 1 ]; then
    install -d "/etc/systemd/system/$RADIOD.service.d"
    install -m 0644 "$MAL/config/radiod-lxc-fastvare.conf" "/etc/systemd/system/$RADIOD.service.d/lxc-fastvare.conf"
    systemctl daemon-reload
fi

# Multicast på loopback trengs når radiod og wspr-decoded går på samme maskin.
# (Sjekker fila, ikke systemctl cat, fordi det ikke virker i en chroot.)
if [ -e /usr/lib/systemd/system/set_lo_multicast.service ] || [ -e /lib/systemd/system/set_lo_multicast.service ]; then
    systemctl enable set_lo_multicast.service
fi
[ "$TVING_LXC" = 1 ] || ip link set dev lo multicast on || true   # ikke i chrooten, der er lo vertens

# ---------------------------------------------------------------- Icecast
if [ "$ICECAST" = 1 ]; then
    logg "Installerer Icecast med lav forsinkelse"
    echo "icecast2 icecast2/icecast-setup boolean false" | debconf-set-selections
    "${APT[@]}" install --no-install-recommends icecast2
    if [ -f /etc/default/icecast2 ]; then
        sed -i 's/^ENABLE=false/ENABLE=true/' /etc/default/icecast2
    fi
    install -m 0755 "$MAL/proxmox/ringsdr-icecast-oppsett" /usr/local/sbin/ringsdr-icecast-oppsett
    /usr/local/sbin/ringsdr-icecast-oppsett --nye-passord /etc/icecast2/icecast.xml
fi

# Nye Icecast-passord på første oppstart av hver klone av Proxmox-malen.
# Her har vi nettopp laget passord, så merket settes med en gang.
install -m 0644 "$MAL/proxmox/ringsdr-forste-oppstart.service" /etc/systemd/system/
install -d /var/lib/ringsdr
touch /var/lib/ringsdr/forste-oppstart-ferdig
systemctl daemon-reload

# ---------------------------------------------------------------- FFTW
if [ "$WISDOM" = 1 ]; then
    logg "Lager FFTW-wisdom (kan ta flere timer)"
    "$MAL/proxmox/lag-fftw-wisdom.sh"
fi

# ---------------------------------------------------------------- tjenester
logg "Slår på tjenestene"
TJENESTER=(chrony avahi-daemon "$RADIOD" wspr-decoded ringsdr-power ringsdr-wspr ringsdr-forste-oppstart)
[ "$ICECAST" = 1 ] && TJENESTER+=(icecast2)
[ "$ER_VM" = 1 ] && TJENESTER+=(qemu-guest-agent)
# Selvoppdatering fra GitHub virker bare når /opt/ringsdr er en git-klone (docs/oppdatering.md).
[ -d "$MAL/.git" ] && TJENESTER+=(ringsdr-oppdater.timer)
systemctl enable "${TJENESTER[@]}"

if [ "$START" = 1 ]; then
    systemctl restart chrony avahi-daemon "$RADIOD" wspr-decoded ringsdr-power
    [ "$ICECAST" = 1 ] && systemctl restart icecast2
    # Starter bare når /etc/ringsdr/wspr.env finnes (ConditionPathExists).
    systemctl restart ringsdr-wspr
fi

logg "Ferdig"
cat <<EOF
radiod:          systemctl status $RADIOD   (journalctl -fu $RADIOD)
RX-888:          lsusb -d 04b4:   (00f1 = fastvare lastet, 00f3 = bootloader)
WSPR:            tail -f /var/log/wspr.log
Opplasting:      $( [ -f /etc/ringsdr/wspr.env ] && echo "på ($(tr '\n' ' ' </etc/ringsdr/wspr.env))" || echo "av, kjør igjen med --kallesignal og --lokator" )
Strømsparing:    journalctl -fu ringsdr-power
EOF
[ "$ICECAST" = 1 ] && echo "Icecast:         http://$(hostname).local:8000/  (passord i /etc/ringsdr/icecast.env)"
exit 0
