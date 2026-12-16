#!/bin/bash
# Lager en RingSDR-mottaker fra malen og gir den hele USB3-kontrolleren som
# RX-888 står i (PCIe-passthrough). Kjøres på Proxmox-verten. Se docs/proxmox.md.
#
#   proxmox/ny-mottaker.sh --navn ringsdr-hf --usb 0000:03:00.0 \
#       --kallesignal <KALLESIGNAL> --lokator <LOKATOR>
#
#   --navn NAVN          navnet på VM-en (blir også vertsnavnet)
#   --usb ADRESSE        PCI-adressen til USB3-kontrolleren (se proxmox/finn-usb.sh),
#                        eller navnet på en Resource Mapping (Datacenter → Resource Mappings)
#   --uten-usb           lag VM-en uten kontrolleren (for å prøve malen)
#   --kallesignal / --lokator
#                        mottakerstasjonen på wsprnet. Uten disse lastes ingen
#                        WSPR-spotter opp (kan settes senere, se docs/proxmox.md)
#   --mal 9000           ID til malen
#   --vmid ID            ID til den nye VM-en (standard: neste ledige)
#   --lagring LAGER      hvor disken skal ligge (standard: samme som malen)
#   --snippets local     lager med innholdstypen «snippets»
#   --kjerner 4 --minne 4096
#   --ikke-start         lag VM-en, men ikke start den
set -euo pipefail

MAL=9000
VMID=""
NAVN=""
USB=""
UTEN_USB=0
KALLESIGNAL=""
LOKATOR=""
LAGRING=""
SNIPPETS=local
KJERNER=""
MINNE=""
START=1

while [ $# -gt 0 ]; do
    case "$1" in
        --navn) NAVN=${2:?}; shift 2 ;;
        --usb) USB=${2:?}; shift 2 ;;
        --uten-usb) UTEN_USB=1; shift ;;
        --kallesignal) KALLESIGNAL=${2:?}; shift 2 ;;
        --lokator) LOKATOR=${2:?}; shift 2 ;;
        --mal) MAL=${2:?}; shift 2 ;;
        --vmid) VMID=${2:?}; shift 2 ;;
        --lagring) LAGRING=${2:?}; shift 2 ;;
        --snippets) SNIPPETS=${2:?}; shift 2 ;;
        --kjerner) KJERNER=${2:?}; shift 2 ;;
        --minne) MINNE=${2:?}; shift 2 ;;
        --ikke-start) START=0; shift ;;
        -h|--help) sed -n '2,22p' "$0"; exit 0 ;;
        *) echo "Ukjent valg: $1" >&2; exit 2 ;;
    esac
done

logg() { printf '\n==> %s\n' "$*"; }
feil() { echo "FEIL: $*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || feil "må kjøres som root på Proxmox-verten"
[[ "$NAVN" =~ ^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$ ]] || feil "--navn må være et gyldig vertsnavn (små bokstaver, tall og bindestrek)"
qm config "$MAL" 2>/dev/null | grep '^template: 1' >/dev/null || feil "fant ingen mal med ID $MAL. Lag den med proxmox/lag-mal.sh"
[ -n "$VMID" ] || VMID=$(pvesh get /cluster/nextid)
qm status "$VMID" >/dev/null 2>&1 && feil "VM $VMID finnes allerede"

if [ -n "$KALLESIGNAL$LOKATOR" ]; then
    [[ "$KALLESIGNAL" =~ ^[A-Za-z0-9/]{3,12}$ ]] || feil "kallesignalet ser ikke riktig ut: '$KALLESIGNAL'"
    [[ "$LOKATOR" =~ ^[A-Ra-r]{2}[0-9]{2}([A-Xa-x]{2})?$ ]] || feil "lokatoren må ha 4 eller 6 tegn, som AB12 eller AB12cd: '$LOKATOR'"
    KALLESIGNAL=${KALLESIGNAL^^}
fi

# ---------------------------------------------------------------- USB-kontrolleren
HOSTPCI=""
if [ "$UTEN_USB" = 0 ]; then
    [ -n "$USB" ] || feil "oppgi USB3-kontrolleren med --usb (finn den med proxmox/finn-usb.sh), eller --uten-usb"
    if [[ "$USB" =~ ^([0-9a-fA-F]{4}:)?[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.[0-7]$ ]]; then
        [[ "$USB" =~ ^[0-9a-fA-F]{4}: ]] || USB="0000:$USB"
        USB=${USB,,}
        DEV=/sys/bus/pci/devices/$USB
        [ -e "$DEV" ] || feil "fant ingen PCI-enhet $USB"
        [ "$(cat "$DEV/class")" = 0x0c0330 ] || echo "Advarsel: $USB er ikke en xHCI (USB3)-kontroller (klasse $(cat "$DEV/class"))" >&2
        [ -e "$DEV/iommu_group" ] || feil "$USB har ingen IOMMU-gruppe. IOMMU er ikke slått på, se docs/proxmox.md"
        # Kontrolleren må ikke være i bruk av en annen VM.
        kort=${USB#0000:}
        brukt=$(grep -lE "^hostpci[0-9]+:[[:space:]]*(0000:)?${kort%.*}" /etc/pve/qemu-server/*.conf 2>/dev/null || true)
        [ -z "$brukt" ] || feil "$USB brukes allerede av: $(echo "$brukt" | xargs -n1 basename | tr '\n' ' ')"
        # Advar hvis verten selv har noe koblet til kontrolleren (tastatur, disk …).
        andre=$(for u in "$DEV"/usb*/*/; do
                    [ -f "$u/idVendor" ] || continue
                    id="$(cat "$u/idVendor"):$(cat "$u/idProduct")"
                    case "$id" in 04b4:00f1|04b4:00f3) ;; *) echo "  $id $(cat "$u/product" 2>/dev/null)";; esac
                done)
        if [ -n "$andre" ]; then
            echo "Advarsel: disse USB-enhetene står også på $USB og forsvinner fra verten når VM-en starter:" >&2
            echo "$andre" >&2
        fi
        HOSTPCI="$USB,pcie=1"
    else
        HOSTPCI="mapping=$USB,pcie=1"
    fi
fi

# ---------------------------------------------------------------- klon
logg "Kloner malen $MAL til VM $VMID ($NAVN)"
KLON_VALG=(--name "$NAVN" --full 1)
[ -n "$LAGRING" ] && KLON_VALG+=(--storage "$LAGRING")
qm clone "$MAL" "$VMID" "${KLON_VALG[@]}"

SETT=(--onboot 1 --description "RingSDR-mottaker $NAVN ${KALLESIGNAL:+($KALLESIGNAL $LOKATOR)}, klonet fra mal $MAL $(date +%F). Se docs/proxmox.md.")
[ -n "$HOSTPCI" ] && SETT+=(--hostpci0 "$HOSTPCI")
[ -n "$KJERNER" ] && SETT+=(--cores "$KJERNER")
[ -n "$MINNE" ] && SETT+=(--memory "$MINNE")

if [ -n "$KALLESIGNAL" ]; then
    pvesm status --content snippets 2>/dev/null | awk 'NR>1{print $1}' | grep -x "$SNIPPETS" >/dev/null \
        || feil "lageret '$SNIPPETS' tar ikke imot snippets (se docs/proxmox.md)"
    SNIPPET_NAVN="ringsdr-$VMID.yaml"
    SNIPPET_STI=$(pvesm path "$SNIPPETS:snippets/$SNIPPET_NAVN")
    mkdir -p "$(dirname "$SNIPPET_STI")"
    # Fila må ligge igjen: Proxmox leser den hver gang VM-en starter.
    cat > "$SNIPPET_STI" <<EOF
#cloud-config
# RingSDR-mottaker $NAVN (VM $VMID), laget av proxmox/ny-mottaker.sh.
# Gjelder bare første oppstart. Senere endringer gjøres i /etc/ringsdr/wspr.env i VM-en.
write_files:
  - path: /etc/ringsdr/wspr.env
    permissions: '0644'
    content: |
      RINGSDR_CALL=$KALLESIGNAL
      RINGSDR_GRID=$LOKATOR
runcmd:
  - [sed, -i, 's|^description = .*|description = "RingSDR $KALLESIGNAL $LOKATOR"|', /etc/radio/radiod@ringsdr-hf.conf]
  - [systemctl, try-restart, radiod@ringsdr-hf]
  - [systemctl, restart, ringsdr-wspr]
EOF
    SETT+=(--cicustom "vendor=$SNIPPETS:snippets/$SNIPPET_NAVN")
fi

qm set "$VMID" "${SETT[@]}"

if [ "$START" = 1 ]; then
    logg "Starter VM $VMID"
    qm start "$VMID"
fi

cat <<EOF

VM $VMID ($NAVN) er laget${HOSTPCI:+ med USB3-kontrolleren ($HOSTPCI)}.
Første oppstart tar et par minutter (cloud-init, pakkeoppdateringer).

  qm guest cmd $VMID network-get-interfaces   # IP-adressen
  ssh <bruker>@<ip>
  lsusb -d 04b4:                              # RX-888: 04b4:00f1 når fastvaren er lastet
  journalctl -fu radiod@ringsdr-hf
EOF
