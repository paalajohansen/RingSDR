#!/bin/bash
# Lager en RingSDR-mottaker som privilegert LXC-container på Proxmox, med
# RX-888 fra vertens egen USB. Anbefalt når USB3-kontrolleren ikke kan gis til
# en VM (for eksempel den innebygde Intel-kontrolleren på 8-serie/C220).
# Kjøres på Proxmox-verten fra en utsjekk av repoet. Se docs/proxmox.md.
#
#   proxmox/ny-mottaker-lxc.sh --navn ringsdr-hf --kallesignal <KALLESIGNAL> --lokator <LOKATOR>
#
#   --navn NAVN          vertsnavnet til containeren
#   --kallesignal / --lokator
#                        mottakerstasjonen på wsprnet. Uten disse lastes ingen
#                        WSPR-spotter opp (kan settes senere i /etc/ringsdr/wspr.env)
#   --ctid ID            ID til containeren (standard: neste ledige)
#   --lagring local-lvm  hvor rotfilsystemet skal ligge
#   --mal-lager local    lageret for container-maler (vztmpl)
#   --bro vmbr0          nettverksbroen
#   --disk 64            diskstørrelse i GB
#   --kjerner 4 --minne 4096
#   --ssh-nokkel FIL     offentlige SSH-nøkler for root (standard /root/.ssh/authorized_keys)
#   --kilde              bygg ka9q-radio fra kildekoden i stedet for apt-pakkene
#   --uten-icecast       ikke installer Icecast
#
# Hva skjer:
#   1. Henter siste debian-13-standard-mal med pveam, om den mangler.
#   2. Lager en privilegert container med nesting og /dev/bus/usb bundet inn.
#   3. Legger udev-regelen proxmox/71-rx888-lxc.rules på verten.
#   4. Kopierer repoet inn og kjører scripts/installer-mottaker.sh der.
set -euo pipefail

NAVN=""
CTID=""
LAGRING=local-lvm
MAL_LAGER=local
BRO=vmbr0
DISK=64
KJERNER=4
MINNE=4096
SSH_NOKKEL=/root/.ssh/authorized_keys
KALLESIGNAL=""
LOKATOR=""
INSTALL_VALG=()

while [ $# -gt 0 ]; do
    case "$1" in
        --navn) NAVN=${2:?}; shift 2 ;;
        --ctid) CTID=${2:?}; shift 2 ;;
        --lagring) LAGRING=${2:?}; shift 2 ;;
        --mal-lager) MAL_LAGER=${2:?}; shift 2 ;;
        --bro) BRO=${2:?}; shift 2 ;;
        --disk) DISK=${2:?}; shift 2 ;;
        --kjerner) KJERNER=${2:?}; shift 2 ;;
        --minne) MINNE=${2:?}; shift 2 ;;
        --ssh-nokkel) SSH_NOKKEL=${2:?}; shift 2 ;;
        --kallesignal) KALLESIGNAL=${2:?}; shift 2 ;;
        --lokator) LOKATOR=${2:?}; shift 2 ;;
        --kilde|--uten-icecast) INSTALL_VALG+=("$1"); shift ;;
        -h|--help) sed -n '2,28p' "$0"; exit 0 ;;
        *) echo "Ukjent valg: $1" >&2; exit 2 ;;
    esac
done

logg() { printf '\n==> %s\n' "$*"; }
feil() { echo "FEIL: $*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || feil "må kjøres som root på Proxmox-verten"
command -v pct >/dev/null && command -v pveam >/dev/null || feil "fant ikke pct/pveam. Er dette en Proxmox-vert?"
[[ "$NAVN" =~ ^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$ ]] || feil "--navn må være et gyldig vertsnavn (små bokstaver, tall og bindestrek)"
[[ "$DISK" =~ ^[0-9]+$ ]] || feil "--disk er i GB, som 64"
if [ -n "$KALLESIGNAL$LOKATOR" ]; then
    [[ "$KALLESIGNAL" =~ ^[A-Za-z0-9/]{3,12}$ ]] || feil "kallesignalet ser ikke riktig ut: '$KALLESIGNAL'"
    [[ "$LOKATOR" =~ ^[A-Ra-r]{2}[0-9]{2}([A-Xa-x]{2})?$ ]] || feil "lokatoren må ha 4 eller 6 tegn, som AB12 eller AB12cd: '$LOKATOR'"
    INSTALL_VALG+=(--kallesignal "$KALLESIGNAL" --lokator "$LOKATOR")
fi
[ -s "$SSH_NOKKEL" ] || { echo "Advarsel: ingen SSH-nøkler i $SSH_NOKKEL, bruk pct enter for å komme inn" >&2; SSH_NOKKEL=""; }

REPO=$(cd "$(dirname "$0")/.." && pwd)
[ -x "$REPO/scripts/installer-mottaker.sh" ] || feil "fant ikke scripts/installer-mottaker.sh i $REPO"
[ -n "$CTID" ] || CTID=$(pvesh get /cluster/nextid)
if pct status "$CTID" >/dev/null 2>&1 || qm status "$CTID" >/dev/null 2>&1; then
    feil "ID $CTID er allerede i bruk"
fi

if ! lsusb -d 04b4: >/dev/null 2>&1; then
    echo "Advarsel: fant ingen RX-888 (04b4:00f1/00f3) på verten. Containeren lages likevel." >&2
fi

# ---------------------------------------------------------------- mal
logg "Finner Debian 13-malen"
MAL=$(pveam list "$MAL_LAGER" 2>/dev/null | awk '{print $1}' | grep -E '/debian-13-standard_.*_amd64\.tar\.(zst|gz|xz)$' | sort -V | tail -n1 || true)
if [ -z "$MAL" ]; then
    pveam update >/dev/null
    navn=$(pveam available --section system | awk '{print $2}' | grep -E '^debian-13-standard_.*_amd64\.tar\.(zst|gz|xz)$' | sort -V | tail -n1 || true)
    [ -n "$navn" ] || feil "fant ingen debian-13-standard i pveam available"
    pveam download "$MAL_LAGER" "$navn"
    MAL="$MAL_LAGER:vztmpl/$navn"
fi
echo "  $MAL"

# ---------------------------------------------------------------- udev på verten
logg "Legger udev-regelen for RX-888 på verten"
install -m 0644 "$REPO/proxmox/71-rx888-lxc.rules" /etc/udev/rules.d/71-rx888-lxc.rules
udevadm control --reload
udevadm trigger --subsystem-match=usb --attr-match=idVendor=04b4 || true

# ---------------------------------------------------------------- container
logg "Lager container $CTID ($NAVN)"
VALG=(--hostname "$NAVN" --unprivileged 0 --features nesting=1
      --cores "$KJERNER" --memory "$MINNE" --swap 512
      --rootfs "$LAGRING:$DISK" --net0 "name=eth0,bridge=$BRO,ip=dhcp"
      --onboot 1 --ostype debian
      --description "RingSDR-mottaker $NAVN ${KALLESIGNAL:+(${KALLESIGNAL^^} $LOKATOR)}, privilegert LXC laget $(date +%F) av proxmox/ny-mottaker-lxc.sh. Se docs/proxmox.md.")
[ -n "$SSH_NOKKEL" ] && VALG+=(--ssh-public-keys "$SSH_NOKKEL")
pct create "$CTID" "$MAL" "${VALG[@]}"

# USB-enhetene (major 189) og /dev/bus/usb fra verten. RX-888 bytter adresse
# når fastvaren lastes, så hele mappa bindes inn, ikke én enhet.
cat >> "/etc/pve/lxc/$CTID.conf" <<'EOF'
lxc.cgroup2.devices.allow: c 189:* rwm
lxc.mount.entry: /dev/bus/usb dev/bus/usb none bind,optional,create=dir
EOF

pct start "$CTID"

logg "Venter på nett i containeren"
for _ in $(seq 1 60); do
    pct exec "$CTID" -- getent hosts deb.debian.org >/dev/null 2>&1 && break
    sleep 2
done
pct exec "$CTID" -- getent hosts deb.debian.org >/dev/null 2>&1 || feil "containeren fikk ikke nett. Sjekk DHCP på $BRO (pct enter $CTID)"

# ---------------------------------------------------------------- installasjon
logg "Kopierer repoet inn og installerer"
TAR=$(mktemp --suffix=.tar.gz)
trap 'rm -f "$TAR"' EXIT
tar -C "$REPO" --exclude=.git --exclude=__pycache__ -czf "$TAR" .
pct push "$CTID" "$TAR" /root/ringsdr.tar.gz
pct exec "$CTID" -- sh -c 'rm -rf /opt/ringsdr && mkdir -p /opt/ringsdr && tar -C /opt/ringsdr -xzf /root/ringsdr.tar.gz && rm /root/ringsdr.tar.gz'
if [ -d "$REPO/.git" ] && command -v git >/dev/null; then
    git -C "$REPO" describe --always --dirty 2>/dev/null | pct exec "$CTID" -- tee /opt/ringsdr/VERSJON >/dev/null || true
fi
pct exec "$CTID" -- /opt/ringsdr/scripts/installer-mottaker.sh "${INSTALL_VALG[@]}"

cat <<EOF

Container $CTID ($NAVN) er klar.

  pct enter $CTID
  lsusb -d 04b4:                          # 04b4:00f1 når fastvaren er lastet
  journalctl -fu radiod@ringsdr-hf
  touch /run/ringsdr/radio-on             # hold radioen på for å prøve den nå
EOF
