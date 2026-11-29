# Lydkjeden

```
RX-888 → radiod → RTP-multicast (LAN) → pcmcat → koder → [voter] → Icecast → <audio>
```

## 1. Ut av ka9q-radio

- radiod sender hver kanal som en RTP-strøm med multicast på LAN. Kanalen identifiseres med en **SSRC**, og vi bruker frekvensen i Hz som SSRC, for eksempel `3686000`.
- Kanaler opprettes dynamisk med `tune`.
- `pcmcat` skriver ren PCM fra én SSRC til stdout.

Eksempel (testet ikke ennå, så flaggene må sjekkes mot versjonen av ka9q-radio vi bruker):

```bash
tune -r hf.local -s 3686000 -f 3.686m -m lsb
pcmcat -2 hf.local 3686000 > ring.pcm
```

**Må verifiseres:**
- Samplingsraten per modus. SSB-presets er typisk 12 kHz og FM typisk 24 kHz.
- Byte-rekkefølgen fra `pcmcat`, altså s16le eller s16be.
- Nøyaktig syntaks for `tune` og `pcmcat`, som er endret flere ganger.

## 2. Direkte til Icecast (fase 1, ett sted, uten voter)

```bash
pcmcat -2 hf.local 3686000 \
 | ffmpeg -f s16le -ar 12000 -ac 1 -i - \
   -af "highpass=f=200,lowpass=f=2800,loudnorm" \
   -c:a libmp3lame -b:a 48k -ar 22050 -content_type audio/mpeg \
   icecast://source:PASSORD@ringqso.no:8000/ring-12.mp3
```

- `loudnorm` jevner ut volumet mellom sterke og svake stasjoner, og det betyr mye på SSB.
- Vi bruker MP3 fordi det spilles av overalt, også på eldre iPhones. Opus kan legges til som et ekstra mountpoint.
- Vil vi ta opp ringen, kan `-f tee` skrive til fil samtidig.

## 3. Med voter (fase 2 og videre)

- Agenten koder til **Opus** (cirka 24–32 kbit/s mono) med tidsstempel og sender det utgående til voteren, ikke rett til Icecast.
- Mulige transportprotokoller:
  - **RTP/UDP** er enkelt og har lav forsinkelse, men har ingen innebygd kryptering, så den må få det fra et annet lag.
  - **SRT** har innebygd kryptering med passord og håndterer pakketap bedre. Det er sannsynligvis det beste valget.
- Voteren sender resultatet videre til Icecast. Se [voter.md](voter.md).

## 4. Icecast

- Icecast2 på samme server som ringqso.no, eller på en egen server, bak HTTPS-proxy (`ringqso.no/stream/…` → `localhost:8000`).
- Ett mountpoint per ring: `ring-<ring-id>.mp3`.
- Vi kan i tillegg ha et mountpoint per mottakerplass, `ring-<id>-<sted>.mp3`, slik at lytterne kan velge sted manuelt.
- `status-json.xsl` viser aktive mountpoints og antall lyttere, og ringsiden bruker den.

## 5. Ringsiden

```html
<audio controls preload="none" src="/stream/ring-12.mp3"></audio>
```

- Spilleren skjules når mountpointet ikke er aktivt.
- Siden viser «Sender nå – N lyttere» og hvilken mottaker som er valgt.

## Forsinkelse og båndbredde

- Icecast gir 3–10 s forsinkelse. Det er greit for lyttere, men ikke for å lytte og svare i sanntid. Til det trengs WebRTC.
- Med MP3 på 48 kbit/s gir 100 lyttere cirka 5 Mbit/s fra serveren.
