#!/bin/bash
# Bygger den ferdige RingSDR-containeren (en LXC-mal for Proxmox) som
# proxmox/ny-stasjon.sh laster ned. Kjøres av GitHub Actions
# (.github/workflows/lxc-mal.yml), men virker på hvilken som helst
# Debian/Ubuntu-maskin med root, internett, curl, zstd og git.
#
#   sudo proxmox/bygg-lxc-mal.sh [UTFIL]
#
#   UTFIL   standard: ringsdr-mottaker-amd64.tar.zst i mappa du står i.
#           Ved siden av lages UTFIL.sha256.
#
# Hva skjer:
#   1. Henter siste debian-13-standard fra download.proxmox.com (samme mal som
#      pveam bruker) og sjekker SHA512 mot aplinfo-lista.
#   2. Pakker den ut, legger en git-klone av dette repoet i /opt/ringsdr og
#      kjører scripts/installer-mottaker.sh --lxc --uten-icecast --ikke-start
#      i en chroot.
#   3. Rydder (apt-lister, logger, machine-id, SSH-nøkler) og pakker den
#      sammen igjen. Proxmox lager nye SSH-nøkler og machine-id for hver container.
#
# Kallesignal, lokator og Icecast-passord er IKKE med. De settes av
# proxmox/ny-stasjon.sh når containeren lages.
set -euo pipefail

UT=${1:-ringsdr-mottaker-amd64.tar.zst}
PVE_BILDER=${PVE_BILDER:-https://download.proxmox.com/images}
APLINFO=${APLINFO:-aplinfo-pve-9.dat}
GITHUB_URL=${RINGSDR_GITHUB:-https://github.com/paalajohansen/RingSDR.git}

logg() { printf '\n==> %s\n' "$*"; }
feil() { echo "FEIL: $*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || feil "må kjøres som root"
for p in curl zstd git tar sha512sum; do command -v "$p" >/dev/null || feil "mangler $p"; done

REPO=$(cd "$(dirname "$0")/.." && pwd)
[ -d "$REPO/.git" ] || feil "$REPO er ikke en git-klone (trengs for selvoppdateringen i containeren)"
UT=$(realpath -m "$UT")
ARBEID=$(mktemp -d /var/tmp/ringsdr-mal.XXXXXX)
ROT="$ARBEID/rot"

monterte=()
rydd() {
    local m
    for ((i=${#monterte[@]}-1; i>=0; i--)); do
        m=${monterte[$i]}
        umount -l "$m" 2>/dev/null || true
    done
    rm -rf "$ARBEID"
}
trap rydd EXIT

# ---------------------------------------------------------------- grunnmal
logg "Finner debian-13-standard i $PVE_BILDER/$APLINFO"
curl -fsSL "$PVE_BILDER/$APLINFO" -o "$ARBEID/aplinfo.dat"
# Avsnitt skilt av blanke linjer. Siste versjon av debian-13-standard for amd64.
read -r STED SHA512 < <(awk 'BEGIN{RS=""; FS="\n"}
    /(^|\n)Package: debian-13-standard(\n|$)/ && /(^|\n)Architecture: amd64(\n|$)/ {
        sted=""; sha="";
        for (i=1;i<=NF;i++) {
            if ($i ~ /^Location: /) sted=substr($i,11);
            if ($i ~ /^sha512sum: /) sha=substr($i,12);
        }
        if (sted != "" && sha != "") print sted, sha
    }' "$ARBEID/aplinfo.dat" | sort -V | tail -n1)
[ -n "${STED:-}" ] && [ -n "${SHA512:-}" ] || feil "fant ikke debian-13-standard i $APLINFO"
GRUNN=$(basename "$STED")
echo "  $GRUNN"

curl -fSL --retry 3 "$PVE_BILDER/$STED" -o "$ARBEID/$GRUNN"
echo "$SHA512  $ARBEID/$GRUNN" | sha512sum -c --quiet - || feil "SHA512 stemmer ikke for $GRUNN"

logg "Pakker ut"
mkdir -p "$ROT"
tar -C "$ROT" --numeric-owner -xpf "$ARBEID/$GRUNN"
rm -f "$ARBEID/$GRUNN"

# ---------------------------------------------------------------- repoet
logg "Legger RingSDR i /opt/ringsdr (git-klone, oppdaterer seg selv fra GitHub)"
git clone --quiet --no-local "$REPO" "$ROT/opt/ringsdr"
git -C "$ROT/opt/ringsdr" remote set-url origin "$GITHUB_URL"
git -C "$ROT/opt/ringsdr" checkout --quiet -B main HEAD
VERSJON=$(git -C "$REPO" describe --always --dirty 2>/dev/null || git -C "$REPO" rev-parse --short HEAD)
echo "$VERSJON" > "$ROT/opt/ringsdr/VERSJON"

# ---------------------------------------------------------------- chroot
logg "Installerer i chroot"
for m in proc sys dev dev/pts; do
    mkdir -p "$ROT/$m"
done
mount -t proc proc "$ROT/proc"; monterte+=("$ROT/proc")
mount --rbind /sys "$ROT/sys"; mount --make-rslave "$ROT/sys"; monterte+=("$ROT/sys")
mount --bind /dev "$ROT/dev"; monterte+=("$ROT/dev")
mount --bind /dev/pts "$ROT/dev/pts"; monterte+=("$ROT/dev/pts")

# Navneoppslag fra maskinen vi bygger på. Proxmox skriver sin egen resolv.conf
# når containeren lages.
RESOLV_FOR=""
if [ -L "$ROT/etc/resolv.conf" ] || [ -e "$ROT/etc/resolv.conf" ]; then
    RESOLV_FOR="$ARBEID/resolv.conf.for"
    cp -a "$ROT/etc/resolv.conf" "$RESOLV_FOR"
    rm -f "$ROT/etc/resolv.conf"
fi
cat /etc/resolv.conf > "$ROT/etc/resolv.conf"

# Ingen tjenester skal startes i chrooten.
printf '#!/bin/sh\nexit 101\n' > "$ROT/usr/sbin/policy-rc.d"
chmod 0755 "$ROT/usr/sbin/policy-rc.d"

chroot "$ROT" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root LANG=C.UTF-8 \
    /opt/ringsdr/scripts/installer-mottaker.sh --lxc --uten-icecast --ikke-start

# ---------------------------------------------------------------- rydd
logg "Rydder"
chroot "$ROT" apt-get clean
rm -f "$ROT/usr/sbin/policy-rc.d"
rm -rf "$ROT"/var/lib/apt/lists/* "$ROT"/var/cache/apt/*.bin "$ROT"/tmp/* "$ROT"/var/tmp/*
find "$ROT/var/log" -type f \( -name '*.gz' -o -name '*.[0-9]' \) -delete
find "$ROT/var/log" -type f -exec truncate -s 0 {} +
rm -f "$ROT"/etc/ssh/ssh_host_* "$ROT/root/.bash_history"
: > "$ROT/etc/machine-id"
rm -f "$ROT/var/lib/dbus/machine-id"
rm -f "$ROT/etc/resolv.conf"
[ -n "$RESOLV_FOR" ] && cp -a "$RESOLV_FOR" "$ROT/etc/resolv.conf"
find "$ROT/opt/ringsdr" -name __pycache__ -type d -prune -exec rm -rf {} +

install -d "$ROT/etc/ringsdr"
cat > "$ROT/etc/ringsdr/mal-info" <<EOF
# Den ferdige RingSDR-containeren (proxmox/bygg-lxc-mal.sh)
BYGGET=$(date -u +%Y-%m-%dT%H:%M:%SZ)
VERSJON=$VERSJON
GRUNNMAL=$GRUNN
EOF

for ((i=${#monterte[@]}-1; i>=0; i--)); do
    umount -l "${monterte[$i]}"
done
monterte=()

# ---------------------------------------------------------------- pakk
logg "Pakker $UT"
tar -C "$ROT" --numeric-owner -cpf - . | zstd -q -T0 -19 -o "$UT" -f
( cd "$(dirname "$UT")" && sha256sum "$(basename "$UT")" > "$(basename "$UT").sha256" )
ls -lh "$UT"
cat "$UT.sha256"
