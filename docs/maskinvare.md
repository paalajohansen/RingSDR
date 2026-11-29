# Maskinvare

## Krav

- Mottakeren må se alle ringfrekvensene samtidig. I dag ligger de fleste på 80 m og 60 m (for eksempel 3.607, 3.686 og 5.346 MHz SSB), og noen er på 2 m FM (for eksempel 145.575 MHz).
- Mottakeren må støttes av ka9q-radio, eller kunne kobles til den.
- Den må tåle å stå på 24/7 hos noen andre.

## Anbefalt: RX-888 MkII

- 16-bits direktesamplende SDR. Den dekker hele HF og 6 m i ett vindu på cirka 64 MHz.
- Støttes offisielt i ka9q-radio. En middels x86 klarer full samplingsrate, 129,6 MHz.
- Koster cirka 150 USD.
- **Varme:** Flere har hatt varmeproblemer ved full rate, så ka9q-radio bruker halv rate som standard. Det dekker fortsatt hele HF. Sørg for god kjøling.
- **Tidssynk (valgfritt):** Den kan få ekstern klokke på 27 MHz fra en GPSDO, slik HamSCI gjør. Det gir tidsstempler som er nøyaktige ned på samplenivå, og ingen frekvensdrift mellom stedene. Se [voter.md](voter.md).
- VHF går gjennom en egen tuner (R828D), og da mister du HF samtidig. Bruk en egen mottaker til 2 m.

## Alternativ: SDRplay (RSP1A/RSP1B/RSPdx/RSPduo)

- Ser bare cirka 10 MHz om gangen, så den dekker ikke hele HF. Den dekker likevel 80 m + 60 m (+ 40 m) i ett vindu, og det holder for de fleste ringene i dag.
- **Er ikke offisielt støttet i ka9q-radio**, fordi SDRplay sin driver er lukket kildekode. Det finnes en driver fra Franco Venturi, og siden januar 2025 kan ka9q-radio laste enhetsdrivere dynamisk. Driveren er dårlig vedlikeholdt, så regn med å måtte kompilere og feilsøke selv.
- Krever at SDRplay API er installert.
- **Passer godt til 2 m FM.** SDRutah har vist overvåking og logging av alle 2 m FM-kanaler samtidig med RSP1A og ka9q-radio.

## Alternativ: KiwiSDR 2

- Ferdig boks med webgrensesnitt som dekker 10 kHz–30 MHz og koster cirka 500 EUR.
- Har bare fire samtidige kanaler og kjører ikke ka9q-radio. Den kan likevel brukes som en ekstra kilde via KiwiSDR-protokollen, hvis noen allerede har en.

## Datamaskin på stedet

- Forslag til standard: mini-PC med Intel N100 eller bedre og USB 3. Da har alle stedene lik maskinvare, og feilsøking blir enklere.
- Raspberry Pi 5 eller Orange Pi 5 kan fungere med RX-888 ved redusert samplingsrate, men det må testes.
- Kombinasjonen RX-888 for HF og en SDRplay eller RTL-SDR for 2 m krever **to instanser av radiod**, fordi hver radiod må ha sin egen frontend.

## Beskyttelse av mottakeren (viktig)

En direktesamplende mottaker har ingen båndfiltre foran ADC-en.

- Bruk en limiter eller beskyttelse på inngangen.
- Bruk et MW-kringkastingsfilter, fordi kringkastingsbåndet ellers fyller opp ADC-en.
- På steder der det også sendes, for eksempel multi-op-stasjoner, trengs en egen RX-antenne med god avstand, eller automatisk utkobling ved sending. Ellers blir mottakeren overstyrt eller ødelagt.
- Agenten skal rapportere ADC-overstyring i heartbeaten. Se [agent.md](agent.md).

## Kilder

- ka9q-radio: https://github.com/ka9q/ka9q-radio
- ka9q-radio med SDRplay: https://www.sdrutah.org/info/using_ka9q_radio_with_the_sdrplay.html
- HamSCI HF-mottaker (RX-888 med GPSDO): https://github.com/HamSCI/PSWS_Documentation/wiki/HF-PSWS-Receiver
- UberSDR (RX-888 + ka9q-radio, webbasert): https://ubersdr.org/
- KiwiSDR: https://github.com/jks-prv/KiwiSDR
