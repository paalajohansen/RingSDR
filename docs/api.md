# API på ringqso.no (utkast)

ringqso.no har ingen offentlig API i dag. Dette er et forslag til de endepunktene RingSDR trenger. Alle tider er i ISO 8601 med tidssone.

## `GET /api/rings?from=…&to=…`

Ringplanen for et tidsrom. Den er offentlig, eller krever bare stedets token.

```json
{
  "generated": "2026-11-29T17:00:00+01:00",
  "rings": [
    {
      "id": 12,
      "name": "Eksempelringen",
      "start": "2026-11-30T09:00:00+01:00",
      "end":   "2026-11-30T10:00:00+01:00",
      "frequency_hz": 3686000,
      "mode": "lsb",
      "status": "planned",
      "record": true
    }
  ]
}
```

Åpne spørsmål:
- `end`: Har ringene en sluttid i dag, eller må vi bruke en standardlengde?
- `mode`: ringqso.no bruker «SSB» og «FM». Vi må bestemme om LSB/USB skal utledes fra båndet (LSB under 10 MHz, USB på 60 m) eller lagres eksplisitt.
- Repeaterringer på 2 m: Vi må lytte på **utgangsfrekvensen** til repeateren, ikke på inngangen (offset −600).

## `GET /api/release?channel=stable`

Signert release-manifest. Se [agent.md](agent.md).

```json
{
  "channel": "stable",
  "version": "0.3.1",
  "image": "ghcr.io/paalajohansen/ringsdr-agent@sha256:…",
  "min_agent_version": "0.2.0",
  "request_logs_from": [],
  "signature": "…"
}
```

## `POST /api/heartbeat`

Fra agenten hvert minutt. Krever stedets token.

```json
{
  "site": "jokerud",
  "version": "0.3.1",
  "uptime_s": 86400,
  "cpu_temp_c": 52.0,
  "adc_overload_ratio": 0.0,
  "noise_floor_dbm": { "80m": -118.0, "60m": -121.0 },
  "channels": [ { "ssrc": 3686000, "streaming": true } ],
  "last_error": null,
  "rolled_back": false
}
```

## `GET /api/voter/status`

Fra voteren, for ringsiden: valgt sted og SNR per sted for hver aktiv ring.
