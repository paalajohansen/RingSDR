# Flere mottakere: mikseren

Hver mottaker sender sin egen strøm til Icecast på NAS-en. Mikseren på NAS-en legger dem på samme tidslinje, velger den som hører best, og X-fader over når en annen blir klart bedre. Lytterne og playknappen på ringqso.no bruker den samme adressen som før, `3686.mp3`.

```
mottaker LB7PJ ─ 3686-lb7pj.mp3 ─┐
mottaker LA1ABC ─ 3686-la1abc.mp3 ─┤─► Icecast ─► mikser ─► 3686.mp3 ─► lyttere
                                   …
```

Bakgrunnen for valget (velge, ikke summere) står i [voter.md](voter.md).

## Slik legger du til en mottaker

1. Sett opp mottakeren som vanlig ([proxmox.md](proxmox.md)), med `ICECAST_URL`, `ICECAST_TLS` og `ICECAST_PASSORD` i `/etc/ringsdr/icecast.env`.
2. Legg til kallesignalet i samme fil:

   ```
   RINGSDR_MOTTAKER=LB7PJ
   ```

3. `sudo systemctl restart ringsdr-power`.

Det er alt. Mikseren finner den nye strømmen selv i `status-json.xsl`, og ingenting må endres på NAS-en. Mottakere uten `RINGSDR_MOTTAKER` sender rett til `3686.mp3` som før.

**Sett `RINGSDR_MOTTAKER` på alle mottakerne samtidig.** En mottaker uten kallesignal tar `3686.mp3`, og da får ikke mikseren sende dit. Loggen til mikseren sier da at mountpointet er opptatt.

Klokka må være riktig (NTP) både på mottakerne og på NAS-en. Det er standard på Debian og Synology. Går klokka på NAS-en mer enn 2 s feil, retter mikseren for det selv og skriver en advarsel i loggen.

## Tidskoden ligger i MP3-rammene

Hver MP3-ramme har en «private»-bit i rammehodet som ingen avspiller bruker. Mottakeren (`ringsdr.tidsstempel`) setter én bit per ramme, og hver 64. ramme (1,5 s) starter en blokk med:

- tidspunktet da første sample i rammen kom ut av radiod, i ms (NTP)
- SNR i halve dB
- synk og CRC

Mikseren (`ringsdr.mikser`) leser bitene, og vet da nøyaktig hvilken dekodet sample som hører til hvilket tidspunkt. Lyden blir ikke større, og lytterne merker ingenting.

**Hvorfor ikke Icecast-metadata (StreamTitle)?** Det var første forsøk. Metadata sendes som egne forespørsler og kommer fram uavhengig av lyden. Når lyden henger etter i nettet, for eksempel på 5G, havner tidsstempelet feil i strømmen. I testen med 0,4 s ekstra forsinkelse på lyden ble feilen 0,4 s. Med tidskoden i rammene følger den lyden, og feilen ble 0,0 ms med 0,4–0,7 s ujevn forsinkelse.

Mottakeren sender derfor til Icecast selv (HTTP PUT, som ffmpeg). ffmpeg koder fortsatt lyden med de samme innstillingene som før.

## SNR

SNR regnes ut av lyden på mottakeren, før filteret og `speechnorm`: de sterkeste 50 ms-rammene det siste 1,5 sekundet mot de svakeste de siste 10 sekundene. Uten tale gir det 0–5 dB, og godt signal gir 20–40 dB. Det er et anslag, men det rangerer mottakerne riktig når noen snakker, og det er da valget betyr noe.

Senere kan vi heller bruke SNR fra radiod (statusstrømmen), men det krever mer kode på mottakeren.

## Valget

- Med én mottaker går lyden rett gjennom.
- Mikseren velger mottakeren med best SNR.
- Den bytter når en annen er minst **3 dB bedre i 1 sekund**, med en X-fade på **0,3 s** (lik effekt).
- Forsvinner den valgte mottakeren, tar den neste over med en gang.
- StreamTitle på `3686.mp3` viser hvilken mottaker som er valgt, for eksempel «Mottaker LB7PJ (av 2)». Den står også i `status-json.xsl`.
- Strømmene fra hver mottaker, for eksempel `3686-lb7pj.mp3`, kan også lyttes på direkte.

## Valg på ringqso.no

Playknappen ([web/ringsdr-knapp.js](../web/ringsdr-knapp.js)) viser en meny når det finnes mer enn én strøm for frekvensen (Pål, 17.12.2026):

- **Auto (beste mottaker)** spiller `3686.mp3` fra mikseren. Best lyd, rundt 2,5 s forsinkelse.
- **LB7PJ (minst forsinkelse)** og de andre mottakerne spiller `3686-lb7pj.mp3` direkte, rundt 1 s forsinkelse.

Bytter lytteren mens det spilles, går spilleren over til den nye strømmen med en gang. Valget huskes i nettleseren. Ingen endring trengs på ringqso.no, siden knappen lastes fra sdr.ringqso.no.

## Forsinkelse

Mikseren spiller **1,5 s** bak klokka (`MIKSER_FORSINKELSE` i `synology/docker-compose.yml`). Det gir mottakerne tid til å kode og sende lyden fram, også over 5G. En mottaker som ikke rekker det, blir ikke brukt, og loggen sier fra. Lytteren ligger da omtrent 2,5 s bak, mot cirka 1 s med én mottaker rett til Icecast.

## Drift

```bash
sudo docker logs -f ringsdr-mikser      # på NAS-en
```

Viktige linjer:

| Logg | Betyr |
|---|---|
| `lytter på 3686-lb7pj.mp3 (LB7PJ)` | Ny mottaker funnet |
| `3686-lb7pj.mp3: fant tidskoden` | Mottakeren sender tidskode, og blir brukt |
| `koderen stoppet (er mountpointet opptatt?)` | En mottaker uten `RINGSDR_MOTTAKER` sender til `3686.mp3` |
| `LB7PJ henger for langt etter` | Øk `MIKSER_FORSINKELSE` |
| `klokka her går … feil` | Sjekk NTP på NAS-en |

Mikseren bruker under 1 % CPU per ring på en vanlig maskin (Python og ffmpeg).

## Testet

Lokalt med Icecast 2.4.4 og to falske mottakere med samme lyd og ulik støy, den ene bak en TCP-proxy med 0,4–0,7 s ujevn forsinkelse (17.12.2026):

- Tidskoden ga 0,0 ms forskjell mellom mottakerne.
- Mikseren valgte den med minst støy, byttet til den andre da den ble borte, og tilbake da den kom igjen, uten hopp i tidslinjen.

Ikke testet ennå: ekte mottakere, ekte nett, og hvordan SNR-anslaget oppfører seg med AGC i radiod.
