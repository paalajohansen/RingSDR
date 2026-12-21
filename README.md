# RingSDR

Lytt på ringene på [ringqso.no](https://ringqso.no) direkte i nettleseren, tatt imot av et nett av SDR-mottakere rundt i Norge.

> **Status:** Planleggingsfase. Dokumentasjonen beskriver hvilke valg vi har tatt så langt og hva som gjenstår. Det finnes ennå ingen kode.

## Idé

ringqso.no vet allerede når hver ring går, på hvilken frekvens og i hvilken modus. RingSDR bruker den planen til dette:

1. Hver mottakerplass stiller inn en virtuell mottaker på ringens frekvens noen minutter før start.
2. Lyden sendes til en sentral server.
3. Sentralen velger fortløpende den mottakeren som hører best («voting»).
4. Resultatet strømmes til en lydspiller på ringsiden på ringqso.no, og ringen kan tas opp hvis vi vil.

```
 ┌──────────── Mottakerplass (ikke vår maskinvare) ─────────────┐
 │ Antenne → beskyttelse → RX-888 MkII → radiod (ka9q-radio)    │
 │                                   ↑ tune      ↓ PCM          │
 │                     RingSDR-agent ─┴→ Opus + tidsstempel ────┼──┐
 │   (henter plan og release, sender heartbeat, kun utgående)   │  │
 └──────────────────────────────────────────────────────────────┘  │
                                                                   ▼
 ┌──────────────────────────── Sentral ───────────────────────────────┐
 │ ringqso.no API (plan, signert release-manifest, heartbeat-mottak)  │
 │ Voter (justering, SNR-valg, crossfade) → Icecast → <audio> på side │
 └────────────────────────────────────────────────────────────────────┘
```

## Ny lyttestasjon

Har du en RX-888 og en PC med Proxmox VE, setter du opp en stasjon med én kommando i Proxmox-shellet:

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/paalajohansen/RingSDR/main/proxmox/ny-stasjon.sh)"
```

Den spør om kallesignal, lokator og Icecast-passord. Trinn for trinn, fra tom PC: [docs/ny-stasjon.md](docs/ny-stasjon.md).

## Dokumentasjon

| Dokument | Innhold |
|---|---|
| [docs/arkitektur.md](docs/arkitektur.md) | Oversikt over hele systemet og hvordan delene henger sammen |
| [docs/maskinvare.md](docs/maskinvare.md) | Valg av mottaker (RX-888, SDRplay, KiwiSDR) og beskyttelse av mottakeren |
| [config/radiod@ringsdr-hf.conf](config/radiod@ringsdr-hf.conf) | radiod-oppsett for RX-888 på 1–30 MHz |
| [docs/lydstrom.md](docs/lydstrom.md) | Lydkjeden fra radiod via koding og Icecast til nettleseren |
| [docs/forsinkelse.md](docs/forsinkelse.md) | Hvordan vi får forsinkelsen ned mot 3 sekunder med Icecast, med målinger |
| [web/ringsdr-spiller.js](web/ringsdr-spiller.js) | Spiller med lav forsinkelse til ringsiden |
| [docs/voter.md](docs/voter.md) | Synkronisering av flere mottakere og valg av beste signal |
| [docs/mikser.md](docs/mikser.md) | Mikseren på NAS-en: flere mottakere, tidskode i MP3-rammene, X-fade etter SNR |
| [docs/agent.md](docs/agent.md) | Programvaren på hver mottakerplass: selvoppdatering, sikkerhet, heartbeat |
| [docs/oppdatering.md](docs/oppdatering.md) | Hvordan mottakeren henter ny kode fra GitHub selv (git-klone og timer) |
| [docs/proxmox-oppdatering.md](docs/proxmox-oppdatering.md) | Ukentlig apt-oppdatering og omstart av Proxmox-verten når ingen ring går |
| [docs/strom.md](docs/strom.md) | Strømsparing: radiod står når ingen ring går |
| [docs/wspr.md](docs/wspr.md) | WSPR på alle bånd fra 1 time før til 1 time etter ringene, lastet opp til wsprnet |
| [docs/ny-stasjon.md](docs/ny-stasjon.md) | Trinn for trinn: sett opp en ny lyttestasjon på Proxmox med én kommando |
| [docs/proxmox.md](docs/proxmox.md) | RingSDR på Proxmox: VM-mal med hele USB3-kontrolleren, eller privilegert LXC når kontrolleren ikke kan gis bort |
| [synology/README.md](synology/README.md) | Icecast på Synology bak sdr.ringqso.no, med TLS for både kilden og lytterne |
| [docs/nas.md](docs/nas.md) | Trinn for trinn: sette opp NAS-en på nytt med `synology/installer-nas.sh`, og hva som må tas vare på |
| [docs/api.md](docs/api.md) | Utkast til API-endepunkter på ringqso.no |
| [docs/beslutninger.md](docs/beslutninger.md) | Logg over beslutninger med begrunnelse |
| [docs/veikart.md](docs/veikart.md) | Faser, åpne spørsmål og ting som må verifiseres |

## Prinsipper

- **Mottakerplassene eies av andre.** Vi har ingen fjerntilgang, så programvaren må installere, oppdatere og rapportere om seg selv.
- **Bare utgående forbindelser fra mottakerplassene.** Ingen åpne porter, ingen VPN og ingen kommandoer fra sentralen.
- **Alt som installeres, er signert.** Om noen bryter seg inn på webserveren, skal det ikke kunne gi dem kontroll over mottakerne.
- **Oppdateringer skal ikke ødelegge noe.** Det skal ikke oppdateres under en ring, og en mislykket oppdatering rulles tilbake automatisk.

## Kontakt

Prosjektet drives av LB7PJ, som også drifter ringqso.no.
