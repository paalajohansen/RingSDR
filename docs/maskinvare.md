# Maskinvare

## Krav

- Mottakeren må se alle ringfrekvensene samtidig. I dag ligger de fleste på 80 m og 60 m (for eksempel 3.607, 3.686 og 5.346 MHz SSB), og noen er på 2 m FM (for eksempel 145.575 MHz).
- Mottakeren må støttes av ka9q-radio, eller kunne kobles til den.
- Den må tåle å stå på 24/7 hos noen andre.

## Anbefalt: RX-888 MkII

- 16-bits direktesamplende SDR. Med full samplingsrate (129,6 MHz) dekker den HF og 6 m i ett vindu på cirka 64 MHz.
- Støttes offisielt i ka9q-radio.
- Koster cirka 150 USD.
- **Vi bruker bare 1–30 MHz.** Alle HF-ringene ligger der. Ringer utenfor 1–30 MHz, for eksempel på 2 m, får ingen egen stream, og agenten hopper over dem. Derfor kjører vi RX-888 på halv samplingsrate, 64,8 MHz, som dekker 0–32,4 MHz. Oppsettet ligger i [config/radiod@ringsdr-hf.conf](../config/radiod@ringsdr-hf.conf). Se [Samplingsrate og varme](#samplingsrate-og-varme) under.
- **Tidssynk (valgfritt):** Den kan få ekstern klokke på 27 MHz fra en GPSDO, slik HamSCI gjør. Det gir tidsstempler som er nøyaktige ned på samplenivå, og ingen frekvensdrift mellom stedene. Se [voter.md](voter.md).
- VHF går gjennom en egen tuner (R828D), og da mister du HF samtidig. Vi bruker ikke VHF-inngangen.

## Samplingsrate og varme

RX-888 blir varm, og flere har hatt problemer med overoppheting ved full rate. Det er grunnen til at ka9q-radio bruker 64,8 MHz som standard. Vi skriver likevel `samprate = 64m8` eksplisitt i oppsettet, så ingen skrur opp ved et uhell.

Hva som påvirker temperaturen:

- **Samplingsraten** er det eneste i programvaren som betyr noe. Ved halv rate klokkes ADC-en (LTC2208) og USB-kontrolleren (FX3) halvparten så fort, og datamengden over USB går ned fra over 2 Gbit/s til cirka 1 Gbit/s. Det gir mindre varme i RX-888, men ikke halvparten: en god del av effekten i ADC-en og forsterkeren går uansett.
- **PC-en** får omtrent halve CPU-lasten i radiod, fordi FFT-en bare skal gjøres på halvparten så mange samples. Det senker temperaturen på PC-en mer enn på RX-888, og gjør Raspberry Pi 5 mer realistisk.
- **Forsterkning, demping, dither og randomisering** endrer lite eller ingenting på varmen.
- **Kjøling** betyr mest av alt: luft rundt boksen, gjerne en liten vifte, og ikke plassert i en lukket boks, i sola eller oppå PC-en.

Lavere rate enn 64,8 MHz gir ikke mening for oss. For eksempel gir 54 MHz (to ganger klokka) bare opp til 27 MHz, og da mister vi 10 m. Dessuten lages 64,8 og 129,6 MHz rent fra 27 MHz-klokka, uten brøkdeling, og det gir lavere fasestøy.

**Viktig ved halv rate: bruk et 30 MHz lavpassfilter.** Det innebygde lavpassfilteret i RX-888 slipper gjennom til rundt 60–64 MHz, fordi det er laget for full rate. Ved 64,8 MHz speiles alt mellom 32,4 og 64 MHz ned i HF. For eksempel havner et sterkt signal på 50 MHz på 14,8 MHz. Et eksternt lavpassfilter på 30 MHz foran inngangen, sammen med MW-filteret, fjerner dette.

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
- Raspberry Pi 5 eller Orange Pi 5 kan fungere med RX-888 på 64,8 MHz, men det må testes.
- Kombinasjonen RX-888 for HF og en SDRplay eller RTL-SDR for 2 m krever **to instanser av radiod**, fordi hver radiod må ha sin egen frontend.

## Beskyttelse av mottakeren (viktig)

En direktesamplende mottaker har ingen båndfiltre foran ADC-en.

- Bruk en limiter eller beskyttelse på inngangen.
- Bruk et MW-kringkastingsfilter, fordi kringkastingsbåndet ellers fyller opp ADC-en.
- Bruk et lavpassfilter på 30 MHz, fordi vi kjører på halv samplingsrate. Se [Samplingsrate og varme](#samplingsrate-og-varme).
- På steder der det også sendes, for eksempel multi-op-stasjoner, trengs en egen RX-antenne med god avstand, eller automatisk utkobling ved sending. Ellers blir mottakeren overstyrt eller ødelagt.
- Agenten skal rapportere ADC-overstyring i heartbeaten. Se [agent.md](agent.md).

## Kilder

- ka9q-radio: https://github.com/ka9q/ka9q-radio
- ka9q-radio om RX-888 (samplingsrate og varme): https://github.com/ka9q/ka9q-radio/blob/main/docs/SDR/rx888.md
- ka9q-radio med SDRplay: https://www.sdrutah.org/info/using_ka9q_radio_with_the_sdrplay.html
- HamSCI HF-mottaker (RX-888 med GPSDO): https://github.com/HamSCI/PSWS_Documentation/wiki/HF-PSWS-Receiver
- UberSDR (RX-888 + ka9q-radio, webbasert): https://ubersdr.org/
- KiwiSDR: https://github.com/jks-prv/KiwiSDR
