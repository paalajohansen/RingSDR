#!/bin/bash
# Setter opp en ny RingSDR-mottakerstasjon på en Proxmox VE-vert med én
# kommando. Kjøres som root i shellet på Proxmox-verten:
#
#   bash -c "$(curl -fsSL https://raw.githubusercontent.com/paalajohansen/RingSDR/main/proxmox/ny-stasjon.sh)"
#
# Skriptet spør om kallesignal, lokator og Icecast-passord, laster ned den
# ferdige containeren fra GitHub (bygget av .github/workflows/lxc-mal.yml),
# lager en privilegert LXC-container med RX-888 og starter den.
# Trinn for trinn: docs/ny-stasjon.md.
#
# Alt kan også gis som valg, da spør skriptet ikke om det:
#   --kallesignal K --lokator L   stasjonen (WSPR og navnet på strømmen)
#   ICECAST_PASSORD=...           source-passordet til Icecast, som miljøvariabel
#   --uten-strom                  ikke spør om Icecast-passord (bare WSPR)
#   --ctid ID --navn NAVN         ID og vertsnavn (standard: neste ledige, ringsdr-<kallesignal>)
#   --lagring LAGER --bro BRO     hvor disken skal ligge (standard local-lvm) og nettverksbro (vmbr0)
#   --disk GB --kjerner N --minne MB   standard 64, 4 og 4096
#   --icecast VERT:PORT           standard sdr.ringqso.no:443 (TLS)
#   --uten-selvoppdatering        ikke hent ny kode fra GitHub hver time
#   --uten-vertsoppdatering       ikke oppdater Proxmox-verten selv hver uke
#   --fra-bunnen                  ikke last ned den ferdige containeren, installer alt
#                                 i en ny Debian 13-container (tar 10–20 min)
#   --gren GREN                   git-grenen som brukes (standard main)
#   -j, --ja                      ikke spør om noe som har et standardsvar
set -euo pipefail

GITHUB=paalajohansen/RingSDR
GREN=main
MAL_NAVN=ringsdr-mottaker-amd64.tar.zst

KALLESIGNAL=""
LOKATOR=""
PASSORD=${ICECAST_PASSORD:-}
STROM=1
CTID=""
NAVN=""
LAGRING=""
BRO=vmbr0
DISK=64
KJERNER=4
MINNE=4096
ICECAST=sdr.ringqso.no:443
SELVOPPDATERING=1
VERTSOPPDATERING=1
FRA_BUNNEN=0
JA=0

while [ $# -gt 0 ]; do
    case "$1" in
        --kallesignal) KALLESIGNAL=${2:?}; shift 2 ;;
        --lokator) LOKATOR=${2:?}; shift 2 ;;
        --uten-strom|--uten-strøm) STROM=0; shift ;;
        --ctid) CTID=${2:?}; shift 2 ;;
        --navn) NAVN=${2:?}; shift 2 ;;
        --lagring) LAGRING=${2:?}; shift 2 ;;
        --bro) BRO=${2:?}; shift 2 ;;
        --disk) DISK=${2:?}; shift 2 ;;
        --kjerner) KJERNER=${2:?}; shift 2 ;;
        --minne) MINNE=${2:?}; shift 2 ;;
        --icecast) ICECAST=${2:?}; shift 2 ;;
        --uten-selvoppdatering) SELVOPPDATERING=0; shift ;;
        --uten-vertsoppdatering) VERTSOPPDATERING=0; shift ;;
        --fra-bunnen) FRA_BUNNEN=1; shift ;;
        --gren) GREN=${2:?}; shift 2 ;;
        -j|--ja) JA=1; shift ;;
        -h|--help) sed -n '2,25p' "$0" 2>/dev/null || echo "Se docs/ny-stasjon.md"; exit 0 ;;
        *) echo "Ukjent valg: $1" >&2; exit 2 ;;
    esac
done

UTGIVELSE="https://github.com/$GITHUB/releases/latest/download"
GIT_URL="https://github.com/$GITHUB.git"

if [ -t 1 ]; then F=$'\e[1m'; G=$'\e[32m'; R=$'\e[31m'; Y=$'\e[33m'; N=$'\e[0m'; else F=""; G=""; R=""; Y=""; N=""; fi
logg() { printf '\n%s==> %s%s\n' "$F" "$*" "$N"; }
ok() { printf '    %s✓%s %s\n' "$G" "$N" "$*"; }
advar() { printf '    %s!%s %s\n' "$Y" "$N" "$*" >&2; }
feil() { printf '\n%sFEIL:%s %s\n' "$R" "$N" "$*" >&2; exit 1; }

# Spørsmål leses fra terminalen, så skriptet virker også med curl | bash.
TTY=/dev/tty
kan_spørre() { [ -r "$TTY" ] && [ -w "$TTY" ] && { : <"$TTY"; } 2>/dev/null; }
spør() {   # spør "Tekst" standardsvar -> $SVAR
    local tekst=$1 std=${2:-}
    kan_spørre || feil "kan ikke spørre om «$tekst» uten terminal. Bruk valgene (--help)."
    if [ -n "$std" ]; then printf '%s [%s]: ' "$tekst" "$std" >"$TTY"; else printf '%s: ' "$tekst" >"$TTY"; fi
    IFS= read -r SVAR <"$TTY" || SVAR=""
    SVAR=${SVAR#"${SVAR%%[![:space:]]*}"}; SVAR=${SVAR%"${SVAR##*[![:space:]]}"}
    [ -n "$SVAR" ] || SVAR=$std
}
spør_hemmelig() {
    kan_spørre || feil "kan ikke spørre om passordet uten terminal. Bruk ICECAST_PASSORD=... eller --uten-strom."
    printf '%s: ' "$1" >"$TTY"
    IFS= read -rs SVAR <"$TTY" || SVAR=""
    printf '\n' >"$TTY"
}
ja_nei() {   # ja_nei "Spørsmål" j|n -> 0 for ja
    local std=${2:-n}
    if [ "$JA" = 1 ]; then [ "$std" = j ]; return; fi
    spør "$1 (j/n)" "$std"
    case "$SVAR" in [jJyY]*) return 0 ;; *) return 1 ;; esac
}

# ---------------------------------------------------------------- sjekker
logg "Sjekker Proxmox-verten"
[ "$(id -u)" = 0 ] || feil "må kjøres som root i shellet på Proxmox-verten"
command -v pct >/dev/null && command -v pveam >/dev/null && command -v pvesm >/dev/null \
    || feil "fant ikke pct, pveam og pvesm. Dette skriptet kjøres på en Proxmox VE-vert."
[ "$(dpkg --print-architecture 2>/dev/null)" = amd64 ] || feil "den ferdige containeren finnes bare for amd64 (x86-64)"
ok "$(pveversion 2>/dev/null | head -n1 || echo 'Proxmox VE')"

# RX-888 heter 04b4:00f3 før fastvaren er lastet og 04b4:00f1 etterpå.
RX888=""
for d in /sys/bus/usb/devices/*; do
    [ -f "$d/idVendor" ] || continue
    [ "$(cat "$d/idVendor")" = 04b4 ] || continue
    p=$(cat "$d/idProduct")
    case "$p" in 00f1|00f3) ;; *) continue ;; esac
    fart=$(cat "$d/speed" 2>/dev/null || echo "?")
    RX888="04b4:$p"
    if [ "$p" = 00f1 ] && [ "$fart" != "?" ] && [ "$fart" -lt 5000 ]; then
        advar "RX-888 går på $fart Mbit/s. Den må stå i en USB 3-port (blå) for å klare 64,8 Msps."
    elif [ "$p" = 00f1 ]; then
        ok "RX-888 funnet med fastvare ($fart Mbit/s)"
    else
        ok "RX-888 funnet (venter på fastvare, det er normalt)"
    fi
done
if [ -z "$RX888" ]; then
    advar "fant ingen RX-888 på USB. Sett den i en USB 3-port. Containeren kan lages likevel."
    ja_nei "Fortsette uten RX-888?" j || exit 1
fi

# Bare én container kan bruke RX-888 om gangen.
ANDRE=$(grep -l 'dev/bus/usb' /etc/pve/lxc/*.conf 2>/dev/null | sed 's|.*/||; s|\.conf$||' | tr '\n' ' ' || true)
if [ -n "$ANDRE" ]; then
    advar "container ${ANDRE% } har allerede tilgang til USB. Bare én kan bruke RX-888 om gangen,"
    advar "så stopp den gamle (pct stop <id>) før den nye skal brukes."
fi

# WSPR tåler bare et par sekunders feil, og containeren bruker klokka til verten.
if [ "$(timedatectl show -p NTPSynchronized --value 2>/dev/null || echo no)" = yes ]; then
    ok "klokka er synkronisert (NTP)"
else
    advar "klokka på verten er ikke synkronisert med NTP. WSPR virker ikke med feil klokke."
    advar "Sjekk med: chronyc tracking"
fi

# ---------------------------------------------------------------- spørsmål
logg "Om stasjonen"
while :; do
    [ -n "$KALLESIGNAL" ] || { spør "Kallesignal (som LA1ABC)"; KALLESIGNAL=$SVAR; }
    [[ "$KALLESIGNAL" =~ ^[A-Za-z0-9/]{3,12}$ ]] && break
    advar "«$KALLESIGNAL» ser ikke ut som et kallesignal"; KALLESIGNAL=""
done
KALLESIGNAL=${KALLESIGNAL^^}
while :; do
    [ -n "$LOKATOR" ] || { spør "Lokator, 6 tegn (som JP40oh)"; LOKATOR=$SVAR; }
    [[ "$LOKATOR" =~ ^[A-Ra-r]{2}[0-9]{2}([A-Xa-x]{2})?$ ]] && break
    advar "«$LOKATOR» er ikke en lokator. Den har 2 bokstaver, 2 tall og gjerne 2 bokstaver til."; LOKATOR=""
done
FELT=${LOKATOR:0:2}; RUTE=${LOKATOR:4:2}; LOKATOR="${FELT^^}${LOKATOR:2:2}${RUTE,,}"
[ ${#LOKATOR} = 6 ] || advar "4 tegn virker, men 6 tegn gir riktigere avstand på WSPR-kartene"

if [ "$STROM" = 1 ] && [ -z "$PASSORD" ]; then
    echo "    Lyden fra ringene sendes til $ICECAST. Passordet får du av den som drifter RingSDR."
    echo "    Trykk Enter uten passord for bare WSPR nå. Det kan legges inn senere."
    spør_hemmelig "Icecast-passord"
    PASSORD=$SVAR
fi
case "$PASSORD" in *[[:space:]\'\"\\\$\`]*) feil "passordet kan ikke ha mellomrom, anførselstegn, \\, \$ eller \`" ;; esac

# Navnet på strømmen bruker _ for /, som agenten (streams.receiver_tag). Vertsnavnet bruker -.
TAGG=${KALLESIGNAL,,}; TAGG=${TAGG//\//_}
[ -n "$NAVN" ] || { NAVN=${KALLESIGNAL,,}; NAVN="ringsdr-${NAVN//\//-}"; }
[[ "$NAVN" =~ ^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$ ]] || feil "vertsnavnet «$NAVN» er ugyldig (små bokstaver, tall og bindestrek)"

[ -n "$CTID" ] || CTID=$(pvesh get /cluster/nextid)
if pct status "$CTID" >/dev/null 2>&1 || qm status "$CTID" >/dev/null 2>&1; then
    feil "ID $CTID er allerede i bruk"
fi

# Lager for disken: local-lvm eller local-zfs om de finnes, ellers det første som tar containere.
LAGRE=$(pvesm status -content rootdir 2>/dev/null | awk 'NR>1 && $3=="active"{print $1}')
if [ -z "$LAGRING" ]; then
    for l in local-lvm local-zfs; do
        grep -qx "$l" <<<"$LAGRE" && { LAGRING=$l; break; }
    done
    [ -n "$LAGRING" ] || LAGRING=$(head -n1 <<<"$LAGRE")
fi
[ -n "$LAGRING" ] || feil "fant ikke noe lager som kan ha containere (pvesm status -content rootdir)"
grep -qx "$LAGRING" <<<"$LAGRE" || feil "lageret «$LAGRING» finnes ikke eller tar ikke containere. Velg ett av: $(tr '\n' ' ' <<<"$LAGRE")"
ip link show "$BRO" >/dev/null 2>&1 || feil "nettverksbroen «$BRO» finnes ikke. Bruk --bro."

# Malen lagres på et lager som tar vztmpl (vanligvis local).
MAL_LAGER=$(pvesm status -content vztmpl 2>/dev/null | awk 'NR>1 && $3=="active"{print $1}' | grep -x local || true)
[ -n "$MAL_LAGER" ] || MAL_LAGER=$(pvesm status -content vztmpl 2>/dev/null | awk 'NR>1 && $3=="active"{print $1; exit}')
[ -n "$MAL_LAGER" ] || feil "fant ikke noe lager for container-maler (vztmpl). Slå det på for «local» under Datacenter → Storage."

cat <<EOF

    Kallesignal:  $KALLESIGNAL
    Lokator:      $LOKATOR
    Strøm:        $([ -n "$PASSORD" ] && echo "til $ICECAST som <kHz>-$TAGG.mp3" || echo "av (bare WSPR)")
    Container:    $CTID «$NAVN», $KJERNER kjerner, $MINNE MB minne, $DISK GB på $LAGRING, bro $BRO
    Installasjon: $([ "$FRA_BUNNEN" = 1 ] && echo "fra bunnen (10–20 min)" || echo "ferdig container fra GitHub")
    Oppdatering:  $([ "$SELVOPPDATERING" = 1 ] && echo "henter ny kode fra GitHub hver time" || echo "av")
    Verten:       $([ "$VERTSOPPDATERING" = 1 ] && echo "apt-oppdatering en gang i uka når ingen ring går" || echo "oppdateres ikke automatisk")

EOF
ja_nei "Lage stasjonen nå?" j || { echo "Avbrutt."; exit 1; }

# ---------------------------------------------------------------- udev på verten
logg "Gir containeren tilgang til RX-888 (udev-regel på verten)"
# Samme som proxmox/71-rx888-lxc.rules. udev kjører ikke i containeren.
install -d /etc/udev/rules.d
cat > /etc/udev/rules.d/71-rx888-lxc.rules <<'EOF'
# RingSDR: RX-888 brukes fra en LXC-container (docs/proxmox.md). Bare RX-888 (04b4:00f1/00f3).
SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTRS{idVendor}=="04b4", ATTRS{idProduct}=="00f[13]", MODE="0666"
EOF
udevadm control --reload
udevadm trigger --subsystem-match=usb --attr-match=idVendor=04b4 || true
ok "/etc/udev/rules.d/71-rx888-lxc.rules"

# ---------------------------------------------------------------- pakkekilder og vertsoppdatering
logg "Pakkekilder på verten (pve-no-subscription, ikke enterprise)"
# Se docs/proxmox-oppdatering.md. Oppdatering skjer bare når radiod står.
if curl -fsSL "https://raw.githubusercontent.com/$GITHUB/$GREN/proxmox/oppdater-vert.sh" \
        -o /usr/local/sbin/ringsdr-oppdater-vert.ny \
    && bash -n /usr/local/sbin/ringsdr-oppdater-vert.ny; then
    chmod 755 /usr/local/sbin/ringsdr-oppdater-vert.ny
    mv /usr/local/sbin/ringsdr-oppdater-vert.ny /usr/local/sbin/ringsdr-oppdater-vert
    /usr/local/sbin/ringsdr-oppdater-vert --kilder | sed 's/^/    /'
    ok "enterprise av, pve-no-subscription på"
    if [ "$VERTSOPPDATERING" = 1 ]; then
        /usr/local/sbin/ringsdr-oppdater-vert --installer >/dev/null
        ok "ringsdr-oppdater-vert.timer (hver natt, oppdaterer når det har gått en uke)"
    fi
else
    rm -f /usr/local/sbin/ringsdr-oppdater-vert.ny
    advar "fikk ikke hentet oppdater-vert.sh. Sjekk pakkekildene selv (docs/proxmox-oppdatering.md)."
fi

# ---------------------------------------------------------------- malen
MAL=""
if [ "$FRA_BUNNEN" = 0 ]; then
    logg "Henter den ferdige containeren fra GitHub"
    MAPPE=$(pvesm path "$MAL_LAGER:vztmpl/x.tar.zst" 2>/dev/null | xargs -r dirname || true)
    [ -n "$MAPPE" ] || MAPPE=/var/lib/vz/template/cache
    install -d "$MAPPE"
    SJEKKSUM=$(curl -fsSL "$UTGIVELSE/$MAL_NAVN.sha256" 2>/dev/null | awk '{print $1}' || true)
    if [[ "$SJEKKSUM" =~ ^[0-9a-f]{64}$ ]]; then
        FIL="ringsdr-mottaker-${SJEKKSUM:0:12}.tar.zst"
        if [ -f "$MAPPE/$FIL" ] && echo "$SJEKKSUM  $MAPPE/$FIL" | sha256sum -c --quiet - 2>/dev/null; then
            ok "har den fra før: $FIL"
        else
            curl -fL --retry 3 --progress-bar "$UTGIVELSE/$MAL_NAVN" -o "$MAPPE/$FIL.del" \
                || feil "nedlastingen feilet. Prøv igjen, eller bruk --fra-bunnen."
            echo "$SJEKKSUM  $MAPPE/$FIL.del" | sha256sum -c --quiet - \
                || { rm -f "$MAPPE/$FIL.del"; feil "sjekksummen stemmer ikke. Prøv igjen."; }
            mv "$MAPPE/$FIL.del" "$MAPPE/$FIL"
            ok "$FIL ($(du -h "$MAPPE/$FIL" | cut -f1))"
            # Rydd eldre versjoner.
            find "$MAPPE" -maxdepth 1 -name 'ringsdr-mottaker-*.tar.zst' ! -name "$FIL" -delete
        fi
        MAL="$MAL_LAGER:vztmpl/$FIL"
    else
        advar "fant ingen ferdig container på github.com/$GITHUB/releases. Installerer fra bunnen i stedet."
        FRA_BUNNEN=1
    fi
fi
if [ "$FRA_BUNNEN" = 1 ]; then
    logg "Finner Debian 13-malen"
    MAL=$(pveam list "$MAL_LAGER" 2>/dev/null | awk '{print $1}' | grep -E '/debian-13-standard_.*_amd64\.tar\.(zst|gz|xz)$' | sort -V | tail -n1 || true)
    if [ -z "$MAL" ]; then
        pveam update >/dev/null
        navn=$(pveam available --section system | awk '{print $2}' | grep -E '^debian-13-standard_.*_amd64\.tar\.(zst|gz|xz)$' | sort -V | tail -n1 || true)
        [ -n "$navn" ] || feil "fant ingen debian-13-standard i pveam available"
        pveam download "$MAL_LAGER" "$navn"
        MAL="$MAL_LAGER:vztmpl/$navn"
    fi
    ok "$MAL"
fi

# ---------------------------------------------------------------- container
logg "Lager container $CTID ($NAVN)"
VALG=(--hostname "$NAVN" --unprivileged 0 --features nesting=1
      --cores "$KJERNER" --memory "$MINNE" --swap 512
      --rootfs "$LAGRING:$DISK" --net0 "name=eth0,bridge=$BRO,ip=dhcp"
      --onboot 1 --ostype debian
      --description "RingSDR-mottaker $KALLESIGNAL $LOKATOR, laget $(date +%F) av proxmox/ny-stasjon.sh. Se https://github.com/$GITHUB/blob/main/docs/ny-stasjon.md")
[ -s /root/.ssh/authorized_keys ] && VALG+=(--ssh-public-keys /root/.ssh/authorized_keys)
pct create "$CTID" "$MAL" "${VALG[@]}" >/dev/null

# USB-enhetene (major 189) og /dev/bus/usb fra verten. RX-888 bytter adresse
# når fastvaren lastes, så hele mappa bindes inn, ikke én enhet.
cat >> "/etc/pve/lxc/$CTID.conf" <<'EOF'
lxc.cgroup2.devices.allow: c 189:* rwm
lxc.mount.entry: /dev/bus/usb dev/bus/usb none bind,optional,create=dir
EOF
ok "privilegert container med /dev/bus/usb"

pct start "$CTID"
for _ in $(seq 1 60); do
    pct exec "$CTID" -- getent hosts github.com >/dev/null 2>&1 && break
    sleep 2
done
pct exec "$CTID" -- getent hosts github.com >/dev/null 2>&1 \
    || feil "containeren fikk ikke nett. Sjekk DHCP på $BRO (pct enter $CTID). Slett den med: pct destroy $CTID --purge"
ok "startet og har nett"

if [ "$FRA_BUNNEN" = 1 ]; then
    logg "Installerer RingSDR i containeren (10–20 minutter)"
    pct exec "$CTID" -- env DEBIAN_FRONTEND=noninteractive sh -c 'apt-get update -q && apt-get install -y -q git ca-certificates' >/dev/null
    pct exec "$CTID" -- git clone --quiet --branch "$GREN" "$GIT_URL" /opt/ringsdr
    pct exec "$CTID" -- /opt/ringsdr/scripts/installer-mottaker.sh --uten-icecast
else
    logg "Henter siste RingSDR-kode"
    pct exec "$CTID" -- env RINGSDR_GREN="$GREN" /opt/ringsdr/scripts/oppdater-mottaker.sh --nå \
        || advar "fikk ikke oppdatert koden nå. Containeren prøver selv igjen om en time."
fi

# ---------------------------------------------------------------- stasjonen
logg "Setter kallesignal, lokator og strøm"
SETT=(/opt/ringsdr/scripts/sett-stasjon.sh --kallesignal "$KALLESIGNAL" --lokator "$LOKATOR" --icecast "$ICECAST" --passord-stdin)
printf '%s\n' "$PASSORD" | pct exec "$CTID" -- "${SETT[@]}" | sed 's/^/    /'
if [ "$SELVOPPDATERING" = 0 ]; then
    pct exec "$CTID" -- systemctl disable --now ringsdr-oppdater.timer >/dev/null 2>&1 || true
fi

IP=$(pct exec "$CTID" -- hostname -I 2>/dev/null | awk '{print $1}' || true)

cat <<EOF

${G}${F}Stasjonen $KALLESIGNAL er klar${N} i container $CTID ($NAVN${IP:+, $IP}).

Radioen er av til en time før neste ring på ringqso.no, så den sparer strøm.
WSPR går fra en time før til en time etter hver ring, og spottene havner på
wsprnet.org under $KALLESIGNAL.

Sjekk at alt virker (i shellet på Proxmox):
  pct enter $CTID
  touch /run/ringsdr/radio-on          # slå på radioen nå for å prøve
  lsusb -d 04b4:                       # 04b4:00f1 = RX-888 har fått fastvaren
  journalctl -fu radiod@ringsdr-hf     # ingen «dropped»/«overflow»
  tail -f /var/log/wspr.log            # WSPR-spotter hvert partall minutt
  rm /run/ringsdr/radio-on             # gi styringen tilbake til ringplanen

Endre kallesignal, lokator eller passord senere:
  pct enter $CTID
  /opt/ringsdr/scripts/sett-stasjon.sh --help
EOF
