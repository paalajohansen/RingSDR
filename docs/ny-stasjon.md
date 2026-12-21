# Sett opp en ny lyttestasjon

Denne guiden er for deg som vil sette opp en RingSDR-mottaker hjemme eller på en hytte. Når du er ferdig, hører stasjonen på ringene fra [ringqso.no](https://ringqso.no) og sender lyden til `sdr.ringqso.no`. Rundt ringene lytter den også etter WSPR på alle HF-bånd og legger spottene ut på [wsprnet.org](https://wsprnet.org) under kallesignalet ditt.

Du installerer Proxmox selv. Resten gjør ett skript som du limer inn i Proxmox.

| Steg | Hva | Tid |
|---|---|---|
| 1 | Skaff utstyret | |
| 2 | Installer Proxmox VE | 20 min |
| 3 | Gjør Proxmox klar | 5 min |
| 4 | Koble til RX-888 | 1 min |
| 5 | Kjør installasjonen | 5 min |
| 6 | Sjekk at alt virker | 10 min |

## 1. Utstyr

- **En x86-64-PC** (Intel eller AMD) som kan stå på hele tiden. En brukt mini-PC holder fint. Den trenger minst **4 kjerner, 8 GB minne, 128 GB SSD** og **en USB 3-port** (ofte blå). Kablet nettverk er best. 5G-ruter går også.
- **RX-888 MkII** med USB 3-kabelen som følger med.
- **Antenne for HF** og helst **et 30 MHz lavpassfilter** foran RX-888, så sterke signaler over 30 MHz ikke speiles ned i HF. Se [maskinvare.md](maskinvare.md).
- **En USB-pinne på minst 2 GB** til Proxmox-installasjonen.
- **Kallesignalet ditt** og **lokatoren** med 6 tegn (for eksempel `JP40oh`). Lokatoren står i loggprogrammet ditt, eller finn den på et lokatorkart på nett.
- **Icecast-passordet** for `sdr.ringqso.no`. Det får du av den som drifter RingSDR. Uten det virker WSPR, men lyden fra ringene sendes ikke. Det kan legges inn senere.

## 2. Installer Proxmox VE

1. Last ned siste **Proxmox VE ISO Installer** fra [proxmox.com/downloads](https://www.proxmox.com/en/downloads).
2. Skriv den til USB-pinnen med [balenaEtcher](https://etcher.balena.io/) eller [Rufus](https://rufus.ie/) (velg «DD-modus» hvis Rufus spør).
3. Start PC-en fra USB-pinnen (ofte F12, F11 eller Esc under oppstart) og velg **Install Proxmox VE (Graphical)**.
4. Følg installasjonen:
   - **Disk:** SSD-en i PC-en. Standardvalget (ext4 med LVM) er fint.
   - **Land og tidssone:** Norway, Europe/Oslo.
   - **Passord og e-post:** passordet er for brukeren `root`. Skriv det ned.
   - **Nettverk:** la den ta adressen den foreslår, eller gi den en fast adresse i ditt hjemmenett. Vertsnavnet kan for eksempel være `pve.lan`.
5. Ta ut USB-pinnen når den starter på nytt. Skjermen viser nå en adresse som `https://192.168.1.50:8006`.

## 3. Gjør Proxmox klar

1. Åpne adressen fra steg 2 i nettleseren på en annen PC. Nettleseren advarer om sertifikatet. Det er normalt, velg å gå videre.
2. Logg inn som `root` med passordet ditt, «Linux PAM» som realm. Meldingen om abonnement kan du lukke. RingSDR trenger ikke abonnement.
3. Slå på de gratis oppdateringene: velg maskinen din i venstre kolonne (under «Datacenter»), så **Updates → Repositories**.
   - Trykk **Add** og velg **No-Subscription**.
   - Marker de to som heter **enterprise** (`pve-enterprise` og `ceph … enterprise`) og trykk **Disable**.
4. Gå til **Updates**, trykk **Refresh**, og så **Upgrade**. Et vindu åpnes og spør om du vil fortsette. Svar `y`. Start maskinen på nytt etterpå hvis den ber om det (**Reboot** øverst til høyre).

## 4. Koble til RX-888

Sett RX-888 i en **USB 3-port** på Proxmox-maskinen. Den må stå i USB 3. I en USB 2-port henger den seg eller mister data.

Ikke bruk USB-hub. Har PC-en flere USB 3-porter og én av dem gir problemer, prøv en annen.

## 5. Kjør installasjonen

1. I Proxmox: velg maskinen din i venstre kolonne og trykk **>_ Shell**.
2. Lim inn denne linja og trykk Enter (lim inn med Ctrl+Shift+V eller høyreklikk):

   ```bash
   bash -c "$(curl -fsSL https://raw.githubusercontent.com/paalajohansen/RingSDR/main/proxmox/ny-stasjon.sh)"
   ```

3. Svar på spørsmålene:

   ```
   Kallesignal (som LA1ABC): LA1ABC
   Lokator, 6 tegn (som JP40oh): JP40oh
   Icecast-passord:                      (vises ikke når du skriver)

       Kallesignal:  LA1ABC
       Lokator:      JP40oh
       Strøm:        til sdr.ringqso.no:443 som <kHz>-la1abc.mp3
       Container:    100 «ringsdr-la1abc», 4 kjerner, 4096 MB minne, 64 GB på local-lvm, bro vmbr0
       Installasjon: ferdig container fra GitHub
       Oppdatering:  henter ny kode fra GitHub hver time

   Lage stasjonen nå? (j/n) [j]:
   ```

4. Skriptet laster ned den ferdige containeren (rundt 300 MB), lager den, starter den og skriver ut hva du kan sjekke. Det tar et par minutter.

Hva skriptet gjør:

- Sjekker at RX-888 står i USB og at klokka på maskinen går riktig. WSPR virker ikke hvis klokka går mer enn et par sekunder feil.
- Legger en udev-regel på Proxmox-maskinen, så containeren får bruke RX-888 (`/etc/udev/rules.d/71-rx888-lxc.rules`).
- Laster ned den ferdige containeren fra [GitHub-utgivelsene](https://github.com/paalajohansen/RingSDR/releases) og sjekker SHA-256.
- Lager en privilegert LXC-container med RX-888 bundet inn, som starter av seg selv når maskinen starter.
- Setter kallesignal, lokator og Icecast-passord i containeren.

Står det `FEIL:`, se [Feilsøking](#feilsøking).

## 6. Sjekk at alt virker

Radioen står av når ingen ring går, for å spare strøm. For å prøve den nå, i Proxmox-shellet (bytt `100` med nummeret skriptet skrev):

```bash
pct enter 100
touch /run/ringsdr/radio-on          # slå på radioen nå
sleep 30
lsusb -d 04b4:                       # skal vise 04b4:00f1 (fastvaren er lastet)
journalctl -u radiod@ringsdr-hf -n 30   # skal ikke si «dropped» eller «overflow»
tail -f /var/log/wspr.log            # WSPR-spotter hvert partall minutt (Ctrl+C for å avslutte)
```

Etter 5–10 minutter skal kallesignalet ditt være med på [wsprnet.org](https://www.wsprnet.org/drupal/wsprnet/spotquery) (søk på «Reporter»). Gi styringen tilbake til ringplanen når du er ferdig:

```bash
rm /run/ringsdr/radio-on
exit
```

Når neste ring nærmer seg, starter radioen en time før, og lyden fra stasjonen din kan velges i spilleren på ringqso.no.

## Endre noe senere

Kallesignal, lokator eller Icecast-passord:

```bash
pct enter 100
/opt/ringsdr/scripts/sett-stasjon.sh --kallesignal LA1ABC --lokator JP40oh
/opt/ringsdr/scripts/sett-stasjon.sh --passord-stdin      # skriv passordet og trykk Enter
```

Stasjonen henter ny RingSDR-kode fra GitHub selv hver time, men ikke mens en ring strømmes ([oppdatering.md](oppdatering.md)). Du trenger ikke gjøre noe. Proxmox-maskinen selv får `apt`-oppdateringer en gang i uka, og startes på nytt etter en ny kjerne, men bare når ingen ring går ([proxmox-oppdatering.md](proxmox-oppdatering.md)).

## Valg for installasjonen

Skriptet kan også kjøres uten spørsmål, eller med andre innstillinger. Legg valgene til bak `bash -c "..."` med `--` først:

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/paalajohansen/RingSDR/main/proxmox/ny-stasjon.sh)" -- --kallesignal LA1ABC --lokator JP40oh --uten-strom --ja
```

| Valg | Betyr |
|---|---|
| `--kallesignal`, `--lokator` | Ikke spør om disse |
| `--uten-strom` | Ikke spør om Icecast-passord, bare WSPR |
| `--ctid 120`, `--navn ringsdr-hytta` | Nummer og navn på containeren |
| `--lagring local-zfs`, `--bro vmbr1` | Hvor disken skal ligge og hvilket nettverk den skal på |
| `--disk 64`, `--kjerner 4`, `--minne 4096` | Størrelsen på containeren |
| `--uten-selvoppdatering` | Ikke hent ny kode fra GitHub hver time |
| `--uten-vertsoppdatering` | Ikke oppdater Proxmox-maskinen selv hver uke |
| `--fra-bunnen` | Installer alt i en tom Debian 13-container i stedet for å laste ned den ferdige (10–20 min) |
| `--ja` | Svar standardsvaret på alle ja/nei-spørsmål |

Passordet kan gis som miljøvariabel: `ICECAST_PASSORD=... bash -c "..."`.

## Godt å vite

- **Containeren er privilegert.** Det trengs for at den skal få bruke RX-888 direkte. Det betyr at root i containeren i praksis er root på Proxmox-maskinen. Sammen med selvoppdateringen betyr det at den som kan endre `main` i [RingSDR-repoet](https://github.com/paalajohansen/RingSDR), kan styre maskinen din. Vil du ikke det, bruk `--uten-selvoppdatering`. Kjør ikke andre viktige ting på samme Proxmox-maskin hvis du er i tvil.
- **Bare én container kan bruke RX-888 om gangen.** Lager du en ny stasjon på samme maskin, stopp den gamle først (`pct stop <nummer>`).
- **Klokka kommer fra Proxmox-maskinen.** Proxmox synkroniserer klokka med chrony fra før. Sjekk med `chronyc tracking` på verten.
- **Strømmen heter `<kHz>-<kallesignal>.mp3`** (for eksempel `3686-la1abc.mp3`). Mikseren på `sdr.ringqso.no` velger den stasjonen som hører best, og lytterne kan også velge din direkte ([mikser.md](mikser.md)). To stasjoner kan ikke ha samme kallesignal.
- **Ingen porter må åpnes** i ruteren. Stasjonen sender alt ut selv.

## Feilsøking

| Problem | Hva du kan gjøre |
|---|---|
| `fant ingen RX-888 på USB` | Sjekk kabelen og prøv en annen USB 3-port. `lsusb` i Proxmox-shellet skal vise `04b4:00f3` eller `04b4:00f1`. |
| `RX-888 går på 480 Mbit/s` | Den står i en USB 2-port. Flytt den til en blå USB 3-port. |
| `klokka på verten er ikke synkronisert` | Sjekk `chronyc tracking` og at maskinen når internett. |
| `containeren fikk ikke nett` | Containeren får adresse med DHCP på `vmbr0`. Sjekk at ruteren deler ut adresser, eller bruk `--bro` hvis nettet ditt heter noe annet. Slett den halvferdige containeren med `pct destroy <nummer> --purge` og prøv igjen. |
| `nedlastingen feilet` / `sjekksummen stemmer ikke` | Prøv igjen. Virker det ikke, bruk `--fra-bunnen`. |
| `lageret «local-lvm» finnes ikke` | Har du installert Proxmox med ZFS, heter det `local-zfs`. Skriptet velger selv, men du kan gi det med `--lagring`. |
| radiod sier «Access denied» | Udev-regelen virker ikke. Trekk ut RX-888 og sett den inn igjen. |
| Ingen WSPR-spotter | Sjekk antennen, klokka (`timedatectl` i containeren) og `/var/log/wspr.log`. Se [wspr.md](wspr.md). |
| Mer | [proxmox.md](proxmox.md#feilsøking) har flere feil og løsninger. |

## Hvordan den ferdige containeren lages

GitHub Actions ([.github/workflows/lxc-mal.yml](../.github/workflows/lxc-mal.yml)) kjører [proxmox/bygg-lxc-mal.sh](../proxmox/bygg-lxc-mal.sh), og legger resultatet ut som en [utgivelse](https://github.com/paalajohansen/RingSDR/releases) med SHA-256. Den tar Proxmox sin egen `debian-13-standard`-mal, legger en git-klone av repoet i `/opt/ringsdr` og kjører [scripts/installer-mottaker.sh](../scripts/installer-mottaker.sh) i en chroot. Kallesignal, lokator og passord er ikke med. De settes av [proxmox/ny-stasjon.sh](../proxmox/ny-stasjon.sh) når stasjonen lages.

Den bygges på nytt når installasjonen endres på `main`, hver mandag (sikkerhetsoppdateringer fra Debian), og når noen trykker «Run workflow» under Actions. De 5 siste utgivelsene beholdes. Endringer i agenten trenger ingen ny container, fordi stasjonene henter koden selv.
