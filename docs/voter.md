# Flere mottakere og valg av beste signal

Det som er bygget, står i [mikser.md](mikser.md): MP3 via Icecast med tidskode i rammene, ikke Opus/RTP som foreslått under.

## Mål

Hver deltaker i en ring står sterkt et eller annet sted i landet. Med mottakere flere steder kan sentralen fortløpende velge den som hører best. Prinsippet er det samme som i «voting»-systemer på repeaternett, for eksempel AllStarLink Voter/RTCM.

## Hvorfor vi ikke summerer signalene

- På HF går signalet til hver mottaker langs forskjellige veier gjennom ionosfæren. Fase og forsinkelse varierer tilfeldig. På 3,6 MHz er én periode cirka 280 ns, mens forskjellen i forsinkelse mellom stedene er på flere millisekunder og drifter.
- SSB har ingen bærebølge å låse fasen på. Demodulerte SSB-signaler med ulik fase kan delvis kansellere hverandre når de summeres.
- Selv med god tidssynk gir en rå sum kamfiltereffekt og ekko.
- Koherent kombinering (maximal ratio combining) går an i teorien, men fungerer bare når alle mottakerne har godt signal, og da er gevinsten liten.

**Konklusjon:** Vi velger mottaker, eller vekter etter SNR, per kort tidsrom. Vi summerer ikke.

## Algoritme

1. Ta imot Opus-strømmer med tidsstempel fra alle stedene, med jitterbuffer på 0,3–0,5 s, slik at vi holder oss under 3 sekunder totalt (se [forsinkelse.md](forsinkelse.md)).
2. **Grovjustering** etter tidsstemplene.
3. **Finjustering** med krysskorrelasjon av lyden, til innen cirka 1 ms. Forskjellen i veilengde gir noen få ms.
4. **SNR per ramme** (20–100 ms) per sted. ka9q-radio rapporterer SNR og basebåndeffekt per kanal i statusstrømmen. Alternativt kan SNR beregnes fra lyden.
5. **Velg** stedet med best SNR. Bruk hysterese, slik at vi ikke bytter fram og tilbake, og crossfade på 20–50 ms ved bytte.
6. (Senere) Prøv **SNR-vektet miks** når to steder er omtrent like gode.
7. Send resultatet til Icecast. Publiser valgt sted og SNR per sted i en status-API, slik at ringsiden kan vise det.

## Tidssynk

| Nivå | Nøyaktighet | Hva det krever | Hva det holder til |
|---|---|---|---|
| NTP + krysskorrelasjon | noen få ms, deretter under 1 ms | Ingenting ekstra | Valg og crossfade, altså fase 2 |
| GPSDO på RX-888 (27 MHz + 1PPS) | Samplenivå, ingen frekvensdrift | GPSDO og GPS-antenne per sted | Vekting på IQ-nivå, eventuelt mer avansert kombinering senere |

KiwiSDR-nettets TDoA-peiling viser at GPS-synkronisering av mottakere spredt over et stort område fungerer i praksis.

## Faser

1. **Manuelt valg:** Én strøm per sted, og lytterne velger sted på ringsiden. Det samler også data om hvilke steder som hører hvem.
2. **Automatisk valg** etter SNR. Det er her vi får mest gevinst.
3. **SNR-vektet miks.** Det er eksperimentelt.

## Utfordringer

- Det er vanskelig å finne 3–5 mottakerplasser med lite støy rundt i landet. Mulige partnere er NRRL-grupper og klubbstasjoner.
- Mottakerne kan være ulike, og da er SNR-tallene ikke direkte sammenlignbare. Vi må kanskje kalibrere hvert sted mot et kjent signal.
