# RingSDR på Proxmox

> **Ny stasjon?** Bruk [ny-stasjon.md](ny-stasjon.md). Den laster ned en ferdig container og trenger én kommando. Denne siden beskriver hva som ligger under, og VM-veien.

En mottaker kan kjøre på Proxmox VE på to måter:

| | VM med USB3-kontrolleren | Privilegert LXC-container |
|---|---|---|
| Når | Verten har en egen USB3-kontroller som tåler passthrough (for eksempel et Renesas-kort) | Kontrolleren kan ikke gis bort, for eksempel den innebygde Intel-kontrolleren på 8-serie/C220 |
| RX-888 | Hele kontrolleren går til VM-en med PCIe-passthrough | Vertens egen USB-driver, `/dev/bus/usb` bindes inn i containeren |
| Skript | `proxmox/lag-mal.sh` og `proxmox/ny-mottaker.sh` | `proxmox/ny-mottaker-lxc.sh` |
| Prøvd | Nei | **Ja**: 64,8 Msps og 11 WSPR-kanaler uten tap på PVE 9.3.1 (Pål sin vert) |

**Kan kontrolleren ikke gis bort, er LXC anbefalt.** Begge veiene bruker samme installasjon, [scripts/installer-mottaker.sh](../scripts/installer-mottaker.sh). LXC er beskrevet [nederst](#lxc-container).

```
Proxmox-vert
 ├─ USB3-kontroller (PCIe) ──► vfio-pci ──► VM «ringsdr-hf» ──► RX-888 MkII
 └─ mal 9000 «ringsdr-mal»: Debian 13 + ka9q-radio + wsprd + Icecast + RingSDR-agenten
```

Malen bygges av et skript i stedet for å lastes ned som et ferdig image. Da kan den bygges på nytt når koden endres, og alt som er installert, står i repoet.

## Hva som er i malen

| Del | Hvordan | Tjeneste |
|---|---|---|
| Debian 13 (trixie) genericcloud | Lastes ned fra cloud.debian.org, SHA512 sjekkes | |
| ka9q-radio med RX-888-driver | apt-pakkene fra ka9q.net/debian (nøkkelen sjekkes mot fingeravtrykket). Feiler det, bygges den fra kildekoden. | `radiod@ringsdr-hf` |
| WSPR-dekoding | `wspr-decoded` (pakken `ka9q-radio-ft`) og `wsprd` (pakken `wsjtx`) | `wspr-decoded` |
| WSPR-opplasting | `ringsdr wspr`, starter når kallesignal og lokator er satt | `ringsdr-wspr` |
| Strømsparing | `ringsdr power --watch --wspr` | `ringsdr-power` |
| Icecast | Debian-pakken, med `burst-size` og `queue-size` fra [forsinkelse.md](forsinkelse.md) | `icecast2` |
| Klokke | chrony (WSPR tåler bare et par sekunders feil) | `chrony` |
| Navn på LAN | avahi, så `hf.local` og `wspr.local` virker | `avahi-daemon` |
| Proxmox | qemu-guest-agent, seriekonsoll | |

RingSDR ligger i `/opt/ringsdr`, og versjonen malen ble bygget fra, står i `/opt/ringsdr/VERSJON`. Selve installasjonen er [scripts/installer-mottaker.sh](../scripts/installer-mottaker.sh). Den virker også på en vanlig Debian 13-maskin uten Proxmox.

VM-en får 4 kjerner, 4 GB minne og 64 GB disk. Systemet tar rundt 5 GB. Resten er god plass til logger, WSPR-opptakene (hver kanal tar opp en 2-minutters periode før `wsprd` dekoder den) og oppdateringer.

## 1. IOMMU på verten

RX-888 sender 64,8 Msps × 2 byte, altså rundt 130 MB/s, uten pause. Sender vi bare USB-enheten til VM-en (USB-passthrough), går hver pakke gjennom QEMU sin USB-emulering, og det mister ofte data på denne farten. Derfor gir vi VM-en **hele USB3-kontrolleren** med PCIe-passthrough. Da snakker Linux i VM-en rett med kontrolleren, og RX-888 kan dessuten bytte fra bootloader (`04b4:00f3`) til fastvare (`04b4:00f1`) uten at noe på verten må henge med.

Dette krever IOMMU (Intel VT-d eller AMD-Vi).

1. **BIOS/UEFI:** Slå på VT-d (Intel) eller AMD-Vi/IOMMU (AMD), og VT-x/SVM.
2. **Kjernen:** På AMD er IOMMU på fra før. På Intel er den på fra før med kjerne 6.8 og nyere (Proxmox VE 8.2 og senere). Med eldre kjerne må `intel_iommu=on` inn. `iommu=pt` gir litt bedre ytelse for alt som ikke sendes videre, og er trygt å ha med:
   - Starter verten med GRUB (vanlig med LVM/ext4): legg det til i `GRUB_CMDLINE_LINUX_DEFAULT` i `/etc/default/grub`, og kjør `update-grub`.
   - Starter den med systemd-boot (vanlig med ZFS og UEFI): legg det til på den ene linja i `/etc/kernel/cmdline`, og kjør `proxmox-boot-tool refresh`.
3. **vfio-modulene:**
   ```bash
   printf 'vfio\nvfio_iommu_type1\nvfio_pci\n' > /etc/modules-load.d/vfio.conf
   update-initramfs -u -k all
   reboot
   ```
4. **Sjekk:**
   ```bash
   dmesg | grep -e DMAR -e IOMMU -e AMD-Vi    # skal si at IOMMU/DMAR er slått på
   lsmod | grep vfio
   ```

Vi binder ikke kontrolleren til `vfio-pci` ved oppstart. Proxmox tar den fra `xhci_hcd` selv når VM-en starter. (Binder man med `options vfio-pci ids=…`, tar den alle kontrollere med samme ID, også den verten bruker.)

## 2. Finn kontrolleren

Sett RX-888 i en USB3-port på den kontrolleren den skal ha, og kjør:

```bash
proxmox/finn-usb.sh
```

Den viser hver USB-kontroller med PCI-adresse, IOMMU-gruppe og hva som står i den, og peker ut RX-888:

```
0000:03:00.0  xHCI (USB3)  driver=xhci_hcd
    USB controller: Renesas Technology Corp. uPD720202 USB 3.0 Host Controller
    IOMMU-gruppe 14: alene, kan gis til en VM
    USB 04b4:00f3 480 Mbit/s  FX3 Bootloader  <-- RX-888 (bootloader, venter på fastvare)
    ==> Bruk: proxmox/ny-mottaker.sh --usb 0000:03:00.0 ...
```

Det samme står i Proxmox under Node → System → PCI-enheter, eller med `pvesh get /nodes/$(hostname)/hardware/pci --pci-class-blacklist ""`.

**Hvilken kontroller?** Et eget PCIe-kort med Renesas uPD720201/202 er det tryggeste. De koster lite og tåler å bli tilbakestilt. Den innebygde Intel xHCI-en på 8-serie/C220-brikkesett (Haswell) virker **ikke**: Proxmox får ikke tilbakestilt den, og RX-888 svarer ikke i VM-en (se Feilsøking). Det er prøvd på Pål sin vert. Det samme gjelder USB-passthrough av selve RX-888. Bruk da [LXC](#lxc-container).

Tre ting må stemme:

- **Kontrolleren er alene i IOMMU-gruppen** (broer er greit). Deler den gruppe med noe annet, må alt i gruppa følge med til VM-en. Prøv et annet PCIe-spor.
- **Verten bruker ikke kontrolleren.** Alt som står på den, forsvinner fra verten når VM-en starter. Ikke gi bort kontrolleren med tastaturet eller disken Proxmox starter fra. Skriptet advarer hvis det står noe annet enn RX-888 der.
- **Det er en USB3-port.** Før fastvaren er lastet, viser RX-888 seg på 480 Mbit/s. Det er normalt. Etterpå skal den være på 5000 Mbit/s (sjekk med `lsusb -t` i VM-en).

I en klynge kan du heller lage en Resource Mapping (Datacenter → Resource Mappings → PCI Devices) og bruke navnet på den i `--usb`. Da oppdager Proxmox om maskinvaren er byttet.

## 3. Lag malen

Repoet må ligge på verten. Det er privat, så klon det med din egen GitHub-tilgang, eller kopier det over med `scp`:

```bash
git clone https://github.com/paalajohansen/ringsdr.git /root/ringsdr
cd /root/ringsdr
```

Lageret for cloud-init-filer må ta imot snippets. På en vanlig installasjon er det `local`:

```bash
grep -A3 '^dir: local$' /etc/pve/storage.cfg          # se hva det har fra før
pvesm set local --content iso,vztmpl,backup,import,snippets
```

Behold det som står på `content`-linja fra før, og legg til `snippets`. Proxmox VE 9 har også `import` der.

Bygg malen:

```bash
proxmox/lag-mal.sh                         # mal 9000 på local-lvm, bro vmbr0
proxmox/lag-mal.sh --lagring local-zfs     # med ZFS
proxmox/lag-mal.sh --erstatt               # bygg på nytt etter en oppdatering
```

Skriptet laster ned Debian 13, lager VM-en, legger repoet (slik det ligger på verten, også ting som ikke er committet) og installasjonen inn som cloud-init vendor-data og starter den. Installasjonen tar 10–20 minutter. Skriptet følger med via qemu-guest-agent, rydder (nye SSH-nøkler, machine-id og Icecast-passord på hver klone), slår av VM-en og gjør den om til mal.

SSH-nøklene i `/root/.ssh/authorized_keys` på verten legges inn for brukeren `ringsdr`. Bruk `--ssh-nokkel` for en annen fil. Går noe galt, blir VM-en stående, og skriptet viser slutten av `/var/log/ringsdr-installer.log`.

Andre valg: `--vmid`, `--navn`, `--bro`, `--disk`, `--bruker`, `--kilde` (bygg ka9q-radio fra kildekoden), `--uten-icecast` og `--fftw-wisdom` (se under). `proxmox/lag-mal.sh --help` viser alle.

## 4. Lag en mottaker

```bash
proxmox/ny-mottaker.sh --navn ringsdr-hf --usb <adresse> --kallesignal <KALLESIGNAL> --lokator <LOKATOR>
```

Skriptet kloner malen (full klon), legger til `hostpci0: 0000:03:00.0,pcie=1`, setter `onboot`, skriver kallesignal og lokator til `/etc/ringsdr/wspr.env` via cloud-init og starter VM-en. Navnet blir vertsnavnet. Uten `--kallesignal` og `--lokator` dekodes WSPR, men ingenting lastes opp.

Sjekk at alt virker, inne i VM-en:

```bash
lsusb -d 04b4:                         # 04b4:00f1 = RX-888 med fastvare
lsusb -t                               # 5000M på RX-888
journalctl -fu radiod@ringsdr-hf       # ingen «dropped»/«overflow»-meldinger
systemctl status ringsdr-power ringsdr-wspr wspr-decoded
tail -f /var/log/wspr.log              # dekodinger hvert partall minutt når radiod går
timedatectl                            # «System clock synchronized: yes»
```

Husk at `ringsdr-power` stopper radiod når ingen ring går ([strom.md](strom.md)). For å prøve radioen med en gang: `sudo touch /run/ringsdr/radio-on`.

Kallesignal og lokator kan endres senere i `/etc/ringsdr/wspr.env`, og så `sudo systemctl restart ringsdr-wspr`.

### Icecast i VM-en

Icecast i VM-en er for å prøve hele lydkjeden lokalt, med samme oppsett som på ringqso.no. Den lytter på port 8000. Passordene er tilfeldige og forskjellige på hver klone, og source-passordet står i `/etc/ringsdr/icecast.env`:

```bash
sudo sh -c 'set -a; . /etc/ringsdr/icecast.env; /opt/ringsdr/scripts/ring-til-icecast.sh 3686000 test.mp3 12000 lsb'
# lytt på http://ringsdr-hf.local:8000/test.mp3
```

Åpner du mp3-adressen rett i nettleseren, ligger du rundt 9 sekunder bak. Med spilleren er det omtrent 1 sekund: legg en side som `web/eksempel.html` (for eksempel `lytt.html`) og `web/ringsdr-spiller.js` i `/usr/share/icecast2/web`, så de kommer fra samme origin som strømmen. Se [lydstrom.md](lydstrom.md#5-ringsiden).

Skal mottakeren sende rett til Icecast på ringqso.no, settes `ICECAST_URL` og `ICECAST_PASSORD` til den i stedet. Trenger du den ikke, bygg malen med `--uten-icecast`.

## LXC-container

Når USB3-kontrolleren ikke kan gis til en VM, kjører mottakeren i en privilegert LXC-container i stedet. Containeren bruker vertens egen USB-driver, så RX-888 slipper både tilbakestilling og QEMU sin USB-emulering. Dette er prøvd på Pål sin vert (PVE 9.3.1, CT 110): 64,8 Msps og 11 WSPR-kanaler uten tap.

```bash
proxmox/ny-mottaker-lxc.sh --navn ringsdr-hf --kallesignal <KALLESIGNAL> --lokator <LOKATOR>
```

Skriptet gjør dette:

1. Henter siste `debian-13-standard`-mal med `pveam`, om den mangler.
2. Lager containeren med `--unprivileged 0 --features nesting=1`, 4 kjerner, 4 GB minne, 64 GB disk og DHCP på `vmbr0`, og legger til i `/etc/pve/lxc/<id>.conf`:
   ```
   lxc.cgroup2.devices.allow: c 189:* rwm
   lxc.mount.entry: /dev/bus/usb dev/bus/usb none bind,optional,create=dir
   ```
   Hele `/dev/bus/usb` bindes inn, fordi RX-888 får ny adresse når fastvaren lastes.
3. Legger [proxmox/71-rx888-lxc.rules](../proxmox/71-rx888-lxc.rules) i `/etc/udev/rules.d/` **på verten**. udev kjører ikke i containeren, så uten den får brukeren `radio` «Access denied» på RX-888.
4. Kopierer repoet inn og kjører `scripts/installer-mottaker.sh` der. Installasjonen ser selv at den er i en container og legger inn [config/radiod-lxc-fastvare.conf](../config/radiod-lxc-fastvare.conf) som drop-in for `radiod@ringsdr-hf`. Den laster fastvaren med `rx888_boot` før radiod starter, fordi det ellers bare skjer fra udev.

Andre valg: `--ctid`, `--lagring`, `--bro`, `--disk`, `--kjerner`, `--minne`, `--ssh-nokkel`, `--kilde`, `--uten-icecast`. `--help` viser alle.

Ting å vite:

- **Privilegert container betyr at root i containeren i praksis er root på verten.** Det er greit på en maskin vi eier selv, men ikke for mottakerplasser andre eier.
- **Klokka kommer fra verten.** chrony kan ikke stille klokka i en container og starter ikke der. Sørg for at verten synkroniserer (Proxmox har chrony fra før), for WSPR tåler bare et par sekunders feil.
- Udev-regelen gir alle på verten tilgang til RX-888 (`MODE="0666"`), ikke til andre USB-enheter.
- Containeren har ingen qemu-guest-agent. Bruk `pct enter <id>`.
- Oppdatering går som i en VM: kjør installasjonen igjen inne i containeren, eller lag en ny.

Sjekk i containeren:

```bash
lsusb -d 04b4:                         # 04b4:00f1 = fastvaren er lastet
journalctl -u radiod@ringsdr-hf | grep -i -e rx888 -e drop
touch /run/ringsdr/radio-on            # hold radioen på for å prøve den nå
```

## FFTW-wisdom

radiod regner ut en FFT-plan når den starter. Med ferdig «wisdom» blir planen bedre og CPU-lasten lavere. Wisdom gjelder bare den CPU-en den er laget på, så den må lages på samme vert som VM-en kjører på. Derfor har malen CPU-type `host`.

Det tar flere timer for den store FFT-en (1 620 000 punkter på 64,8 MHz), så det er ikke med som standard. Lag den i malen med `proxmox/lag-mal.sh --fftw-wisdom` (da venter skriptet i opptil 8 timer), eller i en ferdig VM:

```bash
sudo /opt/ringsdr/proxmox/lag-fftw-wisdom.sh       # høyst 6 timer, stopper radiod mens den går
```

Fila havner i `/etc/fftw/wisdomf`. radiod skriver «suggest running …» i loggen hvis den mangler wisdom for noe.

## Oppdatere

Malen er et øyeblikksbilde. Når koden endres, finnes det to veier:

- **Bygg malen på nytt** med `proxmox/lag-mal.sh --erstatt` og lag nye mottakere. Ryddigst, men mottakeren må settes opp på nytt.
- **Oppdater i VM-en:** kopier repoet inn og kjør installasjonen igjen. Den kan kjøres flere ganger og beholder kallesignal, lokator og Icecast-passord:
  ```bash
  sudo /opt/ringsdr/scripts/installer-mottaker.sh
  ```

Selvoppdatering med signerte pakker er planlagt for mottakerplasser vi ikke eier ([agent.md](agent.md)). Proxmox-malen er for maskiner vi har tilgang til selv.

## Feilsøking

| Problem | Hva du kan gjøre |
|---|---|
| `qm start` sier «IOMMU not present» | IOMMU er ikke på. Se steg 1 og sjekk BIOS. |
| `qm start` sier at enheten ikke kan tilbakestilles, eller verten henger | Noen kontrollere tåler ikke å bli tilbakestilt, blant annet eldre ASMedia og den innebygde Intel xHCI-en på 8-serie/C220 (se raden under). Bruk et eget kort med Renesas uPD720201/202. |
| Kontrolleren deler IOMMU-gruppe med andre enheter | Prøv et annet PCIe-spor. `pcie_acs_override` finnes, men gjør isolasjonen svakere og anbefales ikke. |
| RX-888 blir stående som `04b4:00f3` | Fastvaren lastes ikke. Sjekk `journalctl -u rx888_boot -u radiod@ringsdr-hf` og at `ka9q-radio-rx888` er installert. |
| radiod mister data («dropped», «overflow») | Sjekk at RX-888 er på 5000M (`lsusb -t`), at VM-en har nok kjerner, og lag FFTW-wisdom. Sjekk at verten ikke sparer strøm på CPU-en (`cpupower frequency-info`). |
| Ingen WSPR-dekodinger | Klokka (`timedatectl`), at radiod går, og `/var/log/wspr.log`. Se [wspr.md](wspr.md). |
| `qm start` sier «Cannot reset device …, no available reset mechanism», og RX-888 gir «device descriptor read/64, error -110» i VM-en | Kontrolleren kan ikke tilbakestilles og virker ikke med passthrough. Sett ofte med den innebygde Intel xHCI-en på 8-serie/C220-brikkesett (Haswell). Bruk [LXC](#lxc-container), eller et eget PCIe-kort (Renesas uPD720201/202). Etterpå henger RX-888 til den trekkes ut og settes inn igjen, og verten må startes på nytt for å få kontrolleren tilbake. USB-passthrough av selve enheten (`usb0: host=04b4:00f3`, `usb1: host=04b4:00f1`) virker heller ikke: QEMU tilbakestiller RX-888 når den kommer tilbake som `00f1`, også med `guest-reset=off`, og da faller den tilbake til bootloaderen. |
| Ingen USB-enheter i VM-en i det hele tatt (`/sys/bus/usb/devices` finnes ikke) | VM-en kjører Debian sin cloud-kjerne, som ikke har USB-drivere. `scripts/installer-mottaker.sh` bytter til `linux-image-amd64`. På en eldre mal: installer den, fjern `linux-image-*cloud*` og start VM-en på nytt. |
| «Access denied» fra radiod i LXC | Udev-regelen mangler på verten. Kjør `udevadm control --reload && udevadm trigger --subsystem-match=usb --attr-match=idVendor=04b4` etter at `proxmox/71-rx888-lxc.rules` er på plass, eller trekk ut og sett inn RX-888. |
| RX-888 blir stående som `04b4:00f3` i LXC | Drop-in-en mangler: `systemctl cat radiod@ringsdr-hf` skal vise `lxc-fastvare.conf`. Kjør installasjonen på nytt. |
| lag-mal.sh blir stående på «venter på at VM-en starter» | Se på konsollen med `qm terminal 9000` (avslutt med Ctrl+O). VM-en må ha nett og få DHCP på broen. |

## Ikke testet ennå

LXC-veien er prøvd for hånd på Pål sin vert. `proxmox/ny-mottaker-lxc.sh` gjør de samme stegene, men er bare kjørt mot en simulert `pct`/`pveam`. VM-veien er sjekket med shellcheck og en simulert `qm`/`pvesm`. Dette må prøves:

- At apt-pakkene fra ka9q.net installerer uten spørsmål (vi forhåndssvarer debconf og legger radiod-oppsettet på plass først).
- At RX-888 på 64,8 Msps går uten tap gjennom PCIe-passthrough i lengre tid.
- Hvor lang tid installasjonen og en kald start av radiod tar i VM-en.
- Proxmox VE 8 og 9 (`qm disk resize`, `import-from` og snippets finnes i begge).
