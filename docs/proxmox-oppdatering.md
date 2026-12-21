# Oppdatering av Proxmox-verten

Verten oppdaterer seg selv en gang i uka med [proxmox/oppdater-vert.sh](../proxmox/oppdater-vert.sh). Dette gjelder selve Proxmox (Debian og PVE-pakkene). Koden i containeren oppdateres for seg, se [oppdatering.md](oppdatering.md).

## Slik virker det

`ringsdr-oppdater-vert.timer` starter skriptet hver natt rundt 04:00. Skriptet

1. gjør ingenting hvis det er mindre enn 7 dager siden forrige oppdatering,
2. gjør ingenting hvis en mottaker er i bruk, altså hvis `radiod` kjører i en container som går (da prøver det igjen neste natt),
3. kjører `apt-get update`, `full-upgrade` og `autoremove`, og beholder egne endringer i konfigurasjonsfiler,
4. starter verten på nytt om 1 minutt hvis en ny kjerne er installert, men bare hvis ingen mottaker har blitt tatt i bruk mens oppdateringen gikk.

Strømsparingen stopper `radiod` når ingen ring går, og starter den 65 minutter før neste ring. Står `radiod`, er det minst en halvtime til den trengs. Det er god tid til oppdatering og omstart. Containerne har `onboot 1`, så de starter av seg selv etterpå.

Skriptet spør ikke ringqso.no-API-et.

## Installere

En ny stasjon satt opp med [ny-stasjon.sh](ny-stasjon.md) får dette automatisk (slå av med `--uten-vertsoppdatering`). På en vert som ble satt opp før, kjør dette én gang som root:

```bash
curl -fsSL https://raw.githubusercontent.com/paalajohansen/ringsdr/main/proxmox/oppdater-vert.sh \
     -o /usr/local/sbin/ringsdr-oppdater-vert
chmod 755 /usr/local/sbin/ringsdr-oppdater-vert
ringsdr-oppdater-vert --installer
ringsdr-oppdater-vert --sjekk
```

`--installer` lager `ringsdr-oppdater-vert.service` og `.timer` i `/etc/systemd/system/`, og innstillingsfila `/etc/default/ringsdr-oppdater-vert` hvis den ikke finnes.

## Pakkekilder

RingSDR bruker den gratis `pve-no-subscription`-kilden, ikke enterprise. Skriptet ordner det selv, både ved installering og før hver oppdatering (en ny Proxmox-versjon kan legge enterprise inn igjen):

- Enterprise-kildene for PVE og Ceph får `Enabled: no` (`.sources`-filer i PVE 9) eller kommenteres ut (`.list`-filer i PVE 8).
- Finnes ingen `pve-no-subscription`, legges `/etc/apt/sources.list.d/proxmox.sources` inn (PVE 8: `pve-no-subscription.list`).

Bare dette, uten noe annet: `ringsdr-oppdater-vert --kilder`.

## Innstillinger

I `/etc/default/ringsdr-oppdater-vert`:

| | Standard | |
|---|---|---|
| `DAGER` | 7 | Minste antall dager mellom hver oppdatering |
| `OMSTART` | ja | `nei`: start aldri på nytt selv, bare logg at omstart trengs |

Er en kjerne festet med `proxmox-boot-tool kernel pin`, vil skriptet tro at den nyeste kjernen ikke kjører, og starte på nytt etter hver oppdatering. Sett da `OMSTART=nei`.

## For hånd

```bash
ringsdr-oppdater-vert --sjekk          # sist oppdatert, mottakere i bruk, pakker som venter
ringsdr-oppdater-vert --nå             # oppdater nå, selv om det ikke har gått en uke
ringsdr-oppdater-vert --kilder         # bare ordne pakkekildene
journalctl -u ringsdr-oppdater-vert    # hva timeren har gjort
systemctl list-timers ringsdr-oppdater-vert.timer
```

`--nå` venter fortsatt hvis en mottaker er i bruk.
