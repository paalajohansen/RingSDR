/*
 * RingSDR-spiller med lav forsinkelse for Icecast (MP3).
 *
 * Vanlig <audio src="..."> spiller fra starten av det den har fått, og
 * henter seg aldri inn igjen hvis nettet hakker. Denne spilleren henter
 * strømmen selv med fetch(), legger den i en MediaSource-buffer og holder
 * avstanden fra det nyeste vi har mottatt til det vi spiller, nede på
 * rundt `maal` sekunder:
 *
 *   - Ligger vi mer enn `maks` sekunder bak, hopper vi fram til
 *     (slutten av bufferen - maal).
 *   - Ligger vi litt bak, spiller vi 4 % fortere til vi har tatt det igjen.
 *     Det hører man knapt på tale.
 *
 * Har nettleseren ikke MediaSource for audio/mpeg (for eksempel eldre
 * iPhone), faller den tilbake til vanlig <audio> og kobler til på nytt hvis
 * forsinkelsen blir for stor.
 *
 * Bruk:
 *   const s = new RingSDRSpiller(document.querySelector("audio"),
 *                                "/stream/ring-12.mp3");
 *   knapp.onclick = () => s.start();   // må startes av et klikk
 *   s.stopp();
 *
 * Gjenoppkobling går mot Icecast, ikke mot ringqso.no-API-et, så
 * regelen om høyst én API-forespørsel i minuttet gjelder ikke her.
 */
(function (global) {
  "use strict";

  var MIME = "audio/mpeg";

  function RingSDRSpiller(audio, url, valg) {
    valg = valg || {};
    this.audio = audio;
    this.url = url;
    this.maal = valg.maal != null ? valg.maal : 0.8; // sekunder bak det nyeste
    this.maks = valg.maks != null ? valg.maks : 2.0; // hopp fram over dette
    this.onstatus = valg.onstatus || function () {};
    this._aktiv = false;
    this._ventetid = 1000;
  }

  RingSDRSpiller.stoetterMSE = function () {
    var MS = global.ManagedMediaSource || global.MediaSource;
    return !!(MS && MS.isTypeSupported && MS.isTypeSupported(MIME) &&
              global.fetch && global.ReadableStream);
  };

  /** Hvor mange sekunder spilleren ligger bak det nyeste den har mottatt. */
  RingSDRSpiller.prototype.etterslep = function () {
    var b = this.audio.buffered;
    if (!b || b.length === 0) return 0;
    return Math.max(0, b.end(b.length - 1) - this.audio.currentTime);
  };

  RingSDRSpiller.prototype.start = function () {
    if (this._aktiv) return;
    this._aktiv = true;
    // Selve play()-kallet må skje i klikket, ellers stopper nettleseren det.
    if (RingSDRSpiller.stoetterMSE()) this._startMSE();
    else this._startEnkel();
    this._timer = setInterval(this._juster.bind(this), 250);
  };

  RingSDRSpiller.prototype.stopp = function () {
    this._aktiv = false;
    clearInterval(this._timer);
    clearTimeout(this._igjen);
    if (this._avbryt) this._avbryt.abort();
    this.audio.pause();
    this.audio.removeAttribute("src");
    this.audio.load();
    this.onstatus("stoppet");
  };

  // ---------- MediaSource ----------

  RingSDRSpiller.prototype._startMSE = function () {
    var self = this;
    var MS = global.ManagedMediaSource || global.MediaSource;
    var ms = new MS();
    var koe = [];
    var sb = null;
    this._ms = ms;
    // ManagedMediaSource (Safari) krever dette på <audio> og <video>.
    this.audio.disableRemotePlayback = true;
    this.audio.src = URL.createObjectURL(ms);
    this.audio.play().catch(function () {});

    function mat() {
      if (!sb || sb.updating || koe.length === 0) return;
      // Kast det vi har spilt, så bufferen ikke blir full.
      var t = self.audio.currentTime;
      if (sb.buffered.length && t - sb.buffered.start(0) > 20) {
        sb.remove(0, t - 5);
        return;
      }
      var deler = koe.splice(0, koe.length);
      var n = 0, i;
      for (i = 0; i < deler.length; i++) n += deler[i].length;
      var samlet = new Uint8Array(n), pos = 0;
      for (i = 0; i < deler.length; i++) { samlet.set(deler[i], pos); pos += deler[i].length; }
      try { sb.appendBuffer(samlet); } catch (e) { self._feil(e); }
    }

    ms.addEventListener("sourceopen", function () {
      sb = ms.addSourceBuffer(MIME);
      sb.mode = "sequence"; // MP3 har ingen tidsstempler
      sb.addEventListener("updateend", mat);
      self._avbryt = new AbortController();
      fetch(self.url, { signal: self._avbryt.signal, cache: "no-store" })
        .then(function (svar) {
          if (!svar.ok) throw new Error("HTTP " + svar.status);
          self._ventetid = 1000;
          self.onstatus("spiller");
          var leser = svar.body.getReader();
          function les() {
            return leser.read().then(function (r) {
              if (r.done) throw new Error("strømmen sluttet");
              koe.push(r.value);
              mat();
              return les();
            });
          }
          return les();
        })
        .catch(function (e) { self._feil(e); });
    }, { once: true });
  };

  // ---------- Reserve: vanlig <audio> ----------

  RingSDRSpiller.prototype._startEnkel = function () {
    var self = this;
    this.audio.src = this.url + (this.url.indexOf("?") < 0 ? "?" : "&") + "t=" + Date.now();
    this.audio.onerror = function () { self._feil(new Error("avspillingsfeil")); };
    this.audio.play().catch(function () {});
    this.onstatus("spiller (enkel modus)");
  };

  // ---------- Felles ----------

  RingSDRSpiller.prototype._juster = function () {
    if (!this._aktiv) return;
    var a = this.audio, slep = this.etterslep();
    if (slep > this.maks) {
      var b = a.buffered;
      try { a.currentTime = b.end(b.length - 1) - this.maal; } catch (e) {}
      a.playbackRate = 1.0;
      // I enkel modus kan ikke alle nettlesere hoppe i en direktestrøm.
      // Hjelper ikke hoppet, kobler vi til på nytt.
      if (!this._ms && this.etterslep() > this.maks + 3) { this._kobleTil(); }
    } else if (slep > this.maal + 0.3) {
      a.playbackRate = 1.04;
    } else if (slep < this.maal) {
      a.playbackRate = 1.0;
    }
  };

  RingSDRSpiller.prototype._feil = function (e) {
    if (!this._aktiv) return;
    if (e && e.name === "AbortError") return;
    this.onstatus("kobler til på nytt …");
    this._kobleTil();
  };

  RingSDRSpiller.prototype._kobleTil = function () {
    var self = this;
    if (this._avbryt) this._avbryt.abort();
    this._ms = null;
    clearTimeout(this._igjen);
    this._igjen = setTimeout(function () {
      if (!self._aktiv) return;
      if (RingSDRSpiller.stoetterMSE()) self._startMSE();
      else self._startEnkel();
    }, this._ventetid);
    this._ventetid = Math.min(this._ventetid * 2, 30000);
  };

  global.RingSDRSpiller = RingSDRSpiller;
})(typeof window !== "undefined" ? window : this);
