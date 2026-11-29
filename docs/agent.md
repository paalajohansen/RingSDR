# RingSDR-agent (programvaren på mottakerplassen)

## Forutsetninger

- Maskinvaren eies av andre. **Vi har ingen fjerntilgang og ingen VPN.**
- Det finnes bare utgående forbindelser. Sentralen kan aldri sende kommandoer, så agenten *henter* alt selv.
- Programvaren må installere, oppdatere og rapportere om seg selv.

## Ansvar

1. Hente ringplanen fra `ringqso.no/api/rings` og lagre den lokalt, slik at stedet fortsetter selv om sentralen er nede.
2. Stille inn kanaler på sin egen radiod med `tune` før hver ring og stoppe dem etterpå. Ringer utenfor 1–30 MHz hoppes over, fordi mottakeren ikke dekker dem.
3. Kode lyden (Opus med tidsstempel) og sende den utgående til voteren.
4. Stoppe radiod når ingen ring går, og starte den igjen i god tid før neste. Se [strom.md](strom.md).
5. Sende heartbeat og status.
6. Oppdatere seg selv på en trygg måte.

## Pakking

- **Ett Docker-image** som inneholder ka9q-radio, agenten og koderen, alle med låste versjoner.
- Det publiseres på GitHub Container Registry og refereres med **digest** (sha256), ikke bare med tag.
- Lokal konfigurasjon ligger i en egen fil eller et eget volum som oppdateringer aldri rører: stedsnavn, token, antenne, bånd, samplingsrate.

## Selvoppdatering

1. Agenten sjekker `ringqso.no/api/release?channel=<stable|beta>` en gang i timen.
2. Manifestet inneholder versjon og image-digest og er **signert** (minisign eller cosign) med en nøkkel som ligger **offline**. Den offentlige nøkkelen er bygget inn i agenten.
3. Manifester uten gyldig signatur avvises.
4. Agenten oppdaterer **bare når ingen ring pågår og ingen starter i løpet av de neste 15 minuttene**.
5. Den henter imaget med digest og starter det.
6. **Helsesjekk:** Finnes RX-888? Kommer det samples? Svarer radiod? Kommer strømmen fram til voteren?
7. Feiler helsesjekken, går agenten automatisk tilbake til forrige image og rapporterer det i heartbeaten.

### Kanaler

- `beta`: Jokerud (LB7PJ) og en eller to stasjoner vi stoler på.
- `stable`: Alle andre. En versjon flyttes hit når den har gått en uke på beta uten problemer.

### Rotasjon av signeringsnøkkel

Vi må bestemme hvordan nøkkelen kan byttes ut hvis den blir kompromittert, for eksempel med to innebygde offentlige nøkler eller en rotasjonsprosedyre. Dette er ikke bestemt ennå. Se [veikart.md](veikart.md).

## Heartbeat (i stedet for fjernvedlikehold)

Sendes hvert minutt til `ringqso.no/api/heartbeat`:

- stedets ID og agentversjon (digest)
- oppetid, CPU-temperatur og CPU-last
- temperatur på RX-888, hvis den er tilgjengelig
- ADC-overstyring (antall eller andel)
- støygulv per bånd
- aktive kanaler og om strømmen fram til voteren virker
- siste feil og eventuell rollback

Logger lastes opp **bare når vi ber om det** via et felt i manifestet. De lastes ikke opp hele tiden.

Dette vises på en statusside på ringqso.no.

## Installasjon for eierne

- Et installasjonsskript setter opp Docker og agenten og spør etter stedsnavn og token.
- Alternativt kan vi lage et ferdig diskbilde for en anbefalt standardmaskin, for eksempel en mini-PC med N100.
- Det skal finnes tydelig dokumentasjon for eieren som forklarer:
  - hva boksen gjør og hva den sender ut (lyd fra ringfrekvensene, status)
  - at ingen kan logge seg inn på den utenfra
  - hvordan den skrus av eller avinstalleres

## Sikkerhet

- Kontrollprotokollen i ka9q-radio har ingen autentisering og skal bare være tilgjengelig på det lokale nettet, aldri eksponert ut.
- Containeren kjører med minst mulig rettigheter. Den trenger bare tilgang til USB-enheten og nettverket.
- Hvert sted har sin egen token, og tokenen kan trekkes tilbake.
