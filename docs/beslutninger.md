# Beslutningslogg

| # | Dato | Beslutning | Begrunnelse |
|---|---|---|---|
| 1 | 2026-11-29 | Bruke **RX-888 MkII** som standardmottaker | Den dekker hele HF i ett vindu, støttes offisielt i ka9q-radio og koster lite |
| 2 | 2026-11-29 | Bruke **ka9q-radio** direkte i stedet for UberSDR | Kanaler kan opprettes dynamisk via kontrollprotokollen, og den er dokumentert. UberSDR sitt API er ikke dokumentert. UberSDR kan fortsatt være en grei måte for eierne å utforske selv. |
| 3 | 2026-11-29 | SDRplay bare som alternativ eller til 2 m | Den har ingen offisiell støtte i ka9q-radio og ser bare cirka 10 MHz om gangen |
| 4 | 2026-11-29 | **Icecast** for distribusjon av lyd, med MP3 som standardformat | Det er enkelt, skalerer godt og spilles av overalt. Forsinkelsen er akseptabel for lyttere. |
| 5 | 2026-11-29 | **Velge eller vekte** mottaker. Ikke summere signalene. | HF-veiene er usammenhengende i fase, og SSB har ingen bærebølge. Se [voter.md](voter.md). |
| 6 | 2026-11-29 | **Ingen WireGuard eller VPN** i selve løsningen | Hvert sted henter plan og sender lyd utgående. Det gir ingen åpne porter og ingen kommandoer fra sentralen. |
| 7 | 2026-11-29 | **Ingen fjernvedlikehold.** Agenten oppdaterer seg selv. | Mottakerplassene eies av andre |
| 8 | 2026-11-29 | **Docker-image med signert manifest**, oppdatering utenom ringer og automatisk rollback | Oppdateringer skal være trygge, kunne etterprøves og ikke ødelegge noe |
| 9 | 2026-11-29 | RX-888 dekker bare **1–30 MHz**, med samplingsrate 64,8 MHz og et eksternt 30 MHz lavpassfilter | Alle HF-ringene ligger under 30 MHz. Ringer utenfor 1–30 MHz, som 2 m, får ingen egen stream, og agenten hopper over dem. Halv rate gir mindre varme i RX-888 og omtrent halve CPU-lasten. Se [maskinvare.md](maskinvare.md#samplingsrate-og-varme). |
| 10 | 2026-11-29 | **Radioen er av når ingen ring går.** radiod stoppes. USB-strømmen til RX-888 kuttes ikke foreløpig, fordi temperaturen trolig går godt ned bare datastrømmen stopper. På 10 min før start, av 15 min etter slutt, og bare av hvis den får stå av minst 30 min. | Ringene går noen timer i uka. Det sparer strøm og varme i RX-888 og PC-en. Ved tvil (ingen eller gammel plan) står radioen på. Se [strom.md](strom.md). |
| 11 | 2026-11-29 | Agenten spør ringqso.no **aldri oftere enn én gang i minuttet**. Dagens ringer hentes hvert 10. minutt, og statusen (pågår eller ikke) hvert minutt. | Vi trenger ikke oftere. Streamen starter 5 min før planlagt start, eller innen et minutt etter at noen trykker start. Se [agent/README.md](../agent/README.md#hvor-ofte-agenten-spør). |
| 12 | 2026-11-29 | Beholde Icecast, men få **forsinkelsen ned mot 3 sekunder**: `burst-size` 8192, ffmpeg uten `loudnorm` og med `-flush_packets 1`, `proxy_buffering off` i nginx og egen spiller som hopper fram i bufferen. Ikke WebRTC. | Lokalt gikk forsinkelsen fra 13,7 s til under 1,2 s. Icecast er fortsatt enkelt og skalerer godt. Se [forsinkelse.md](forsinkelse.md). |
