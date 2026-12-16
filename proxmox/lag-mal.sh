#!/bin/bash
# Bygger en Proxmox-VM-mal for RingSDR-mottakere. Kjøres på Proxmox-verten
# fra en utsjekk av repoet. Se docs/proxmox.md.
#
#   proxmox/lag-mal.sh [valg]
#
#   --vmid 9000            ID til malen (standard 9000)
#   --navn ringsdr-mal     navnet på malen
#   --lagring local-lvm    hvor disken skal ligge
#   --snippets local       lager med innholdstypen «snippets» (for cloud-init)
#   --bro vmbr0            nettverksbroen
#   --disk 64G             diskstørrelse
#   --bruker ringsdr       brukeren cloud-init lager i hver VM
#   --ssh-nokkel FIL       offentlige SSH-nøkler (standard /root/.ssh/authorized_keys)
#   --kilde                bygg ka9q-radio fra kildekoden i stedet for apt-pakkene
#   --uten-icecast         ikke installer Icecast i malen
#   --fftw-wisdom          lag FFTW-wisdom i malen (tar timer, se docs/proxmox.md)
#   --tidsgrense MIN       hvor lenge vi venter på installasjonen (standard 60, 480 med wisdom)
#   --erstatt              slett en eksisterende mal med samme ID først
#
# Hva skjer:
#   1. Laster ned Debian 13 genericcloud og sjekker SHA512.
#   2. Lager en VM (q35, CPU-type host, ingen ballong) og importerer disken.
#   3. Legger repoet og installasjonen inn som cloud-init vendor-data.
#   4. Starter VM-en, som kjører scripts/installer-mottaker.sh.
#   5. Venter via qemu-guest-agent, rydder (proxmox/klargjor-mal.sh), slår av
#      og gjør VM-en om til mal.
# Lag mottakere av malen med proxmox/ny-mottaker.sh.
set -euo pipefail

VMID=9000
NAVN=ringsdr-mal
LAGRING=local-lvm
SNIPPETS=local
BRO=vmbr0
DISK=64G
BRUKER=ringsdr
SSH_NOKKEL=/root/.ssh/authorized_keys
INSTALL_VALG=()
WISDOM=0
TIDSGRENSE=""
ERSTATT=0
IMAGE_URL=https://cloud.debian.org/images/cloud/trixie/latest/debian-13-genericcloud-amd64.qcow2
CACHE=/var/tmp/ringsdr-mal

while [ $# -gt 0 ]; do
    case "$1" in
        --vmid) VMID=${2:?}; shift 2 ;;
        --navn) NAVN=${2:?}; shift 2 ;;
        --lagring) LAGRING=${2:?}; shift 2 ;;
        --snippets) SNIPPETS=${2:?}; shift 2 ;;
        --bro) BRO=${2:?}; shift 2 ;;
        --disk) DISK=${2:?}; shift 2 ;;
        --bruker) BRUKER=${2:?}; shift 2 ;;
        --ssh-nokkel) SSH_NOKKEL=${2:?}; shift 2 ;;
        --kilde|--uten-icecast) INSTALL_VALG+=("$1"); shift ;;
        --fftw-wisdom) INSTALL_VALG+=("$1"); WISDOM=1; shift ;;
        --tidsgrense) TIDSGRENSE=${2:?}; shift 2 ;;
        --erstatt) ERSTATT=1; shift ;;
        --image-url) IMAGE_URL=${2:?}; shift 2 ;;
        -h|--help) sed -n '2,29p' "$0"; exit 0 ;;
        *) echo "Ukjent valg: $1" >&2; exit 2 ;;
    esac
done
[ -n "$TIDSGRENSE" ] || { [ "$WISDOM" = 1 ] && TIDSGRENSE=480 || TIDSGRENSE=60; }

logg() { printf '\n==> %s\n' "$*"; }
feil() { echo "FEIL: $*" >&2; exit 1; }

# ---------------------------------------------------------------- sjekker
[ "$(id -u)" = 0 ] || feil "må kjøres som root på Proxmox-verten"
command -v qm >/dev/null && command -v pvesm >/dev/null || feil "fant ikke qm/pvesm. Er dette en Proxmox-vert?"
[[ "$VMID" =~ ^[0-9]+$ ]] || feil "--vmid må være et tall"
[[ "$BRUKER" =~ ^[a-z_][a-z0-9_-]{0,31}$ ]] || feil "ugyldig brukernavn: $BRUKER"
[ -s "$SSH_NOKKEL" ] || feil "fant ingen SSH-nøkler i $SSH_NOKKEL. Bruk --ssh-nokkel ~/.ssh/id_ed25519.pub"

REPO=$(cd "$(dirname "$0")/.." && pwd)
[ -x "$REPO/scripts/installer-mottaker.sh" ] || feil "fant ikke scripts/installer-mottaker.sh i $REPO"

pvesm status --content snippets 2>/dev/null | awk 'NR>1{print $1}' | grep -x "$SNIPPETS" >/dev/null \
    || feil "lageret '$SNIPPETS' tar ikke imot snippets. Skru det på med:
    pvesm set $SNIPPETS --content $(awk -v s="$SNIPPETS" '$2==s{f=1;next} /^[^ \t]/{f=0} f&&$1=="content"{print $2}' /etc/pve/storage.cfg 2>/dev/null),snippets
eller i Datacenter → Storage → $SNIPPETS → Content → Snippets."
pvesm status --storage "$LAGRING" >/dev/null 2>&1 || feil "fant ikke lageret '$LAGRING'"

if qm status "$VMID" >/dev/null 2>&1; then
    if [ "$ERSTATT" = 1 ] && qm config "$VMID" | grep '^template: 1' >/dev/null; then
        logg "Sletter den gamle malen $VMID"
        qm destroy "$VMID" --purge
    elif [ "$ERSTATT" = 1 ]; then
        feil "VM $VMID finnes og er ikke en mal. Den slettes ikke. Velg en annen --vmid."
    else
        feil "VM $VMID finnes allerede. Bruk --erstatt for å bygge malen på nytt, eller en annen --vmid."
    fi
fi

# ---------------------------------------------------------------- image
logg "Laster ned Debian 13 (genericcloud)"
mkdir -p "$CACHE"
IMG="$CACHE/$(basename "$IMAGE_URL")"
SUMS_URL="$(dirname "$IMAGE_URL")/SHA512SUMS"
curl -fsSL "$SUMS_URL" -o "$CACHE/SHA512SUMS"
# Nedlastingen hoppes over hvis fila vi har, allerede stemmer.
if ! (cd "$CACHE" && grep " $(basename "$IMG")\$" SHA512SUMS | sha512sum -c --status 2>/dev/null); then
    curl -fL --progress-bar "$IMAGE_URL" -o "$IMG.del"
    mv "$IMG.del" "$IMG"
    (cd "$CACHE" && grep " $(basename "$IMG")\$" SHA512SUMS | sha512sum -c) || feil "SHA512 stemmer ikke for $IMG"
fi

# ---------------------------------------------------------------- vendor-data
logg "Lager cloud-init vendor-data"
SNIPPET_NAVN="ringsdr-mal-$VMID.yaml"
SNIPPET_STI=$(pvesm path "$SNIPPETS:snippets/$SNIPPET_NAVN")
mkdir -p "$(dirname "$SNIPPET_STI")"

if [ -d "$REPO/.git" ] && command -v git >/dev/null; then
    REF=$(git -C "$REPO" describe --always --dirty 2>/dev/null || echo ukjent)
else
    REF=ukjent
fi
# Repoet slik det ligger her (også endringer som ikke er committet), uten .git.
REPO_B64=$(tar -C "$REPO" --exclude=.git --exclude=__pycache__ -czf - . | base64 -w0)
VALG_TEKST=${INSTALL_VALG[*]:-}

cat > "$SNIPPET_STI" <<EOF
#cloud-config
# Laget av proxmox/lag-mal.sh for VM $VMID ($REF). Slettes når malen er ferdig.
packages:
  - qemu-guest-agent
write_files:
  - path: /root/ringsdr.tar.gz
    encoding: b64
    permissions: '0600'
    content: $REPO_B64
  - path: /usr/local/sbin/ringsdr-bygg-mal
    permissions: '0755'
    content: |
      #!/bin/sh
      # Kjøres av cloud-init første gang malen starter. lag-mal.sh leser status.
      mkdir -p /var/lib/ringsdr-mal
      echo installerer > /var/lib/ringsdr-mal/status
      rm -rf /opt/ringsdr && mkdir -p /opt/ringsdr
      tar -C /opt/ringsdr -xzf /root/ringsdr.tar.gz
      echo "$REF" > /opt/ringsdr/VERSJON
      if /opt/ringsdr/scripts/installer-mottaker.sh --ikke-start $VALG_TEKST >/var/log/ringsdr-installer.log 2>&1; then
        echo ferdig > /var/lib/ringsdr-mal/status
      else
        echo feilet > /var/lib/ringsdr-mal/status
      fi
runcmd:
  - [systemctl, start, qemu-guest-agent]
  - [/usr/local/sbin/ringsdr-bygg-mal]
EOF

# ---------------------------------------------------------------- VM
logg "Lager VM $VMID ($NAVN)"
qm create "$VMID" --name "$NAVN" --ostype l26 \
    --machine q35 --cpu host --cores 4 --memory 4096 --balloon 0 \
    --net0 "virtio,bridge=$BRO" --scsihw virtio-scsi-single \
    --agent enabled=1 --serial0 socket --vga serial0 \
    --description "RingSDR-mal ($REF), laget $(date +%F) av proxmox/lag-mal.sh. Se docs/proxmox.md i repoet."
qm set "$VMID" --scsi0 "$LAGRING:0,import-from=$IMG,discard=on,ssd=1,iothread=1"
qm disk resize "$VMID" scsi0 "$DISK"
qm set "$VMID" --ide2 "$LAGRING:cloudinit" --boot order=scsi0 \
    --ipconfig0 ip=dhcp --ciuser "$BRUKER" --sshkeys "$SSH_NOKKEL" \
    --cicustom "vendor=$SNIPPETS:snippets/$SNIPPET_NAVN"

logg "Starter VM-en og installerer (høyst $TIDSGRENSE min)"
qm start "$VMID"

# qm guest exec svarer med JSON: {"exitcode":0,"exited":1,"out-data":"ferdig\n"}
ut_data() {
    sed -n 's/.*"out-data" *: *"\(.*\)".*/\1/p' | sed 's/\\n/\n/g; s/\\t/\t/g; s/\\"/"/g'
}
gjest_status() {
    qm guest exec "$VMID" -- cat /var/lib/ringsdr-mal/status 2>/dev/null | ut_data | head -n1 || true
}

slutt=$(( $(date +%s) + TIDSGRENSE * 60 ))
status=""
forrige=""
while [ "$(date +%s)" -lt "$slutt" ]; do
    status=$(gjest_status)
    if [ "$status" != "$forrige" ]; then
        echo "  $(date +%H:%M:%S) ${status:-venter på at VM-en starter og får qemu-guest-agent}"
        forrige=$status
    fi
    case "$status" in ferdig|feilet) break ;; esac
    sleep 20
done

if [ "$status" != ferdig ]; then
    echo >&2
    echo "Installasjonen ble ikke ferdig (status: ${status:-ukjent}). Slutten av loggen:" >&2
    qm guest exec "$VMID" -- tail -n 40 /var/log/ringsdr-installer.log 2>/dev/null | ut_data >&2 || true
    feil "VM $VMID står igjen så du kan se på den (qm terminal $VMID). Slett den med: qm destroy $VMID --purge"
fi

# ---------------------------------------------------------------- mal
logg "Rydder og gjør VM-en om til mal"
qm guest exec "$VMID" --timeout 600 -- /opt/ringsdr/proxmox/klargjor-mal.sh >/dev/null
qm shutdown "$VMID" --timeout 300
qm set "$VMID" --delete cicustom
rm -f "$SNIPPET_STI"
qm template "$VMID"

logg "Malen $VMID ($NAVN) er klar"
cat <<EOF
Lag en mottaker med hele USB3-kontrolleren (finn adressen med proxmox/finn-usb.sh):

  proxmox/ny-mottaker.sh --navn ringsdr-hf --usb <adresse fra finn-usb.sh> --kallesignal <KALLESIGNAL> --lokator <LOKATOR>

Logg inn med: ssh $BRUKER@<ip>   (installasjonsloggen ligger i /var/log/ringsdr-installer.log)
EOF
