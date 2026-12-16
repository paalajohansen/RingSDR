#!/bin/bash
# Viser USB-kontrollerne på Proxmox-verten: PCI-adresse, IOMMU-gruppe, driver
# og hvilke USB-enheter som står i hver. Bruk den til å finne kontrolleren
# RX-888 står i, og sjekke at den kan gis til en VM. Se docs/proxmox.md.
#
#   proxmox/finn-usb.sh
set -uo pipefail

if [ ! -d /sys/kernel/iommu_groups ] || [ -z "$(ls -A /sys/kernel/iommu_groups 2>/dev/null)" ]; then
    echo "IOMMU er IKKE slått på. Se «1. IOMMU på verten» i docs/proxmox.md."
    echo
    iommu=0
else
    iommu=1
fi

funnet=0
for dev in /sys/bus/pci/devices/*; do
    klasse=$(cat "$dev/class")
    case "$klasse" in 0x0c03*) ;; *) continue ;; esac
    funnet=1
    adr=$(basename "$dev")
    case "$klasse" in
        0x0c0330) type="xHCI (USB3)" ;;
        0x0c0320) type="EHCI (USB2)" ;;
        0x0c0310|0x0c0300) type="OHCI/UHCI (USB1)" ;;
        *) type="USB ($klasse)" ;;
    esac
    driver=$(basename "$(readlink "$dev/driver" 2>/dev/null)" 2>/dev/null)
    navn=$(lspci -s "$adr" 2>/dev/null | cut -d' ' -f2-)
    echo "$adr  $type  driver=${driver:-ingen}"
    echo "    $navn"

    if [ "$iommu" = 1 ] && [ -e "$dev/iommu_group" ]; then
        gruppe=$(basename "$(readlink "$dev/iommu_group")")
        andre=()
        for g in "$dev"/iommu_group/devices/*; do
            a=$(basename "$g")
            [ "$a" = "$adr" ] && continue
            # Broer (klasse 0x0604) i samme gruppe er greit.
            case "$(cat "$g/class")" in 0x0604*) continue ;; esac
            andre+=("$a")
        done
        if [ ${#andre[@]} -eq 0 ]; then
            echo "    IOMMU-gruppe $gruppe: alene, kan gis til en VM"
        else
            echo "    IOMMU-gruppe $gruppe: deler gruppe med ${andre[*]}. De må følge med til VM-en."
        fi
    fi

    rx888=0
    enheter=0
    for u in "$dev"/usb*/*/; do
        [ -f "$u/idVendor" ] || continue
        id="$(cat "$u/idVendor"):$(cat "$u/idProduct")"
        prod=$(cat "$u/product" 2>/dev/null || echo "?")
        fart=$(cat "$u/speed" 2>/dev/null || echo "?")
        merk=""
        case "$id" in
            04b4:00f1) merk="  <-- RX-888 (fastvare lastet)"; rx888=1 ;;
            04b4:00f3) merk="  <-- RX-888 (bootloader, venter på fastvare)"; rx888=1 ;;
        esac
        # I bootloader-modus er 480 Mbit/s normalt. Først med fastvare skal den være på 5000.
        if [ "$id" = 04b4:00f1 ] && [ "${fart%%.*}" -lt 5000 ] 2>/dev/null; then
            merk="$merk  OBS: bare $fart Mbit/s, bruk en USB3-port og -kabel"
        fi
        echo "    USB $id ${fart} Mbit/s  $prod$merk"
        enheter=$((enheter + 1))
    done
    if [ "$enheter" = 0 ]; then
        if [ "$driver" = vfio-pci ]; then
            echo "    (gitt til en VM, enhetene vises bare inne i VM-en)"
        else
            echo "    (ingen USB-enheter)"
        fi
    fi
    [ "$rx888" = 1 ] && echo "    ==> Bruk: proxmox/ny-mottaker.sh --usb $adr ..."
    echo
done

[ "$funnet" = 1 ] || echo "Fant ingen USB-kontrollere."
echo "Enheter som står på kontrolleren du gir bort, forsvinner fra verten når VM-en starter."
echo "Ikke gi bort kontrolleren med tastaturet eller disken Proxmox starter fra."
