/*
 * Playknapp for ringqso.no: lytt på en ring rett fra ringsiden.
 *
 * Legg dette der knappen skal stå, med frekvensen til ringen i kHz:
 *
 *   <span data-ringsdr="3686"></span>
 *   <script src="https://sdr.ringqso.no/ringsdr-knapp.js" defer></script>
 *
 * Har du frekvensen i MHz, bruk data-ringsdr-mhz="3.686" i stedet.
 * Skriptet finner strømmen https://sdr.ringqso.no/3686.mp3, som mottakeren
 * sender fra 15 minutter før ringen starter til den er avsluttet.
 *
 * Knappen vises bare når strømmen går. Det sjekkes i status-json.xsl hos
 * Icecast hvert 30. sekund mens siden er synlig. Det går mot Icecast, ikke
 * mot ringqso.no-API-et, så regelen om én API-forespørsel i minuttet gjelder
 * ikke her. Avspillingen bruker ringsdr-spiller.js (under 1 s forsinkelse).
 *
 * Ingen avhengigheter. Utseendet kan endres med CSS på .ringsdr-knapp og
 * .ringsdr-status.
 */
(function () {
  "use strict";

  var skript = document.currentScript;
  var BASE = (skript && skript.src ? skript.src : "https://sdr.ringqso.no/ringsdr-knapp.js")
    .replace(/[^/]*$/, "");
  var SJEKK_MS = 30000;

  function mountFra(el) {
    var khz = el.getAttribute("data-ringsdr");
    var mhz = el.getAttribute("data-ringsdr-mhz");
    var hz = khz ? Math.round(parseFloat(khz.replace(",", ".")) * 1000)
                 : Math.round(parseFloat((mhz || "").replace(",", ".")) * 1e6);
    if (!isFinite(hz) || hz <= 0) return null;
    // Samme navn som agenten lager: kHz, med desimaler bare når de trengs.
    var k = Math.floor(hz / 1000), rest = hz % 1000;
    var tekst = rest ? (k + "." + ("00" + rest).slice(-3)).replace(/0+$/, "") : String(k);
    return tekst + ".mp3";
  }

  function lastSpiller(ferdig) {
    if (window.RingSDRSpiller) return ferdig();
    var s = document.createElement("script");
    s.src = BASE + "ringsdr-spiller.js";
    s.onload = ferdig;
    document.head.appendChild(s);
  }

  function aktiveMounts(json) {
    var kilder = (json && json.icestats && json.icestats.source) || [];
    if (!Array.isArray(kilder)) kilder = [kilder];
    var ut = {};
    kilder.forEach(function (k) {
      var url = k.listenurl || "";
      ut[url.slice(url.lastIndexOf("/") + 1)] = k;
    });
    return ut;
  }

  function lagKnapp(el, mount) {
    el.innerHTML = "";
    var knapp = document.createElement("button");
    knapp.type = "button";
    knapp.className = "ringsdr-knapp";
    knapp.textContent = "▶ Lytt";
    knapp.hidden = true;
    var status = document.createElement("span");
    status.className = "ringsdr-status";
    var lyd = document.createElement("audio");
    el.appendChild(knapp);
    el.appendChild(document.createTextNode(" "));
    el.appendChild(status);
    el.appendChild(lyd);

    var spiller = null, paa = false;
    knapp.onclick = function () {
      if (paa) {
        spiller.stopp();
        knapp.textContent = "▶ Lytt";
        status.textContent = "";
        paa = false;
        return;
      }
      // play() må kalles i klikket. Spilleren er lastet før knappen vises.
      spiller = spiller || new RingSDRSpiller(lyd, BASE + mount, {
        onstatus: function (s) { if (paa) status.textContent = s; }
      });
      spiller.start();
      knapp.textContent = "■ Stopp";
      paa = true;
    };

    return function oppdater(aktive) {
      var k = aktive[mount];
      knapp.hidden = !k && !paa;
      if (!paa) {
        status.textContent = k && k.listeners != null
          ? k.listeners + (k.listeners === 1 ? " lytter" : " lyttere") : "";
      }
    };
  }

  function start() {
    var elementer = document.querySelectorAll("[data-ringsdr],[data-ringsdr-mhz]");
    var oppdaterere = [];
    Array.prototype.forEach.call(elementer, function (el) {
      var mount = mountFra(el);
      if (mount) oppdaterere.push(lagKnapp(el, mount));
    });
    if (!oppdaterere.length) return;

    var timer = null;
    function sjekk() {
      clearTimeout(timer);
      fetch(BASE + "status-json.xsl", { cache: "no-store" })
        .then(function (r) { return r.ok ? r.json() : {}; })
        .catch(function () { return {}; })
        .then(function (json) {
          var aktive = aktiveMounts(json);
          oppdaterere.forEach(function (f) { f(aktive); });
          if (!document.hidden) timer = setTimeout(sjekk, SJEKK_MS);
        });
    }
    document.addEventListener("visibilitychange", function () {
      if (!document.hidden) sjekk(); else clearTimeout(timer);
    });
    lastSpiller(sjekk);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
