FROM debian:trixie-slim
# Icecast for RingSDR (sdr.ringqso.no). Samme Debian-pakke som i Proxmox-malen,
# så icecast.xml og lavforsinkelsesoppsettet er likt (docs/forsinkelse.md).
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends icecast2 media-types \
 && rm -rf /var/lib/apt/lists/*
EXPOSE 8000
# Starter som root for å lese oppsettet, og bytter til icecast2 (changeowner).
CMD ["icecast2", "-c", "/etc/icecast2/icecast.xml"]
