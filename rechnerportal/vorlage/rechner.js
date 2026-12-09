// Rechenlogik aller Rechner. Reine Funktionen: bekommen die Formularwerte, geben Ergebnistexte zurück.
// Läuft komplett im Browser, es wird nichts gespeichert oder gesendet.
(function () {
  const eur = n => n.toLocaleString("de-DE", { style: "currency", currency: "EUR" });
  const zahl = (n, d = 2) => n.toLocaleString("de-DE", { minimumFractionDigits: 0, maximumFractionDigits: d });
  const pos = n => (isFinite(n) && n > 0 ? n : 0);

  // Basiszinssatz nach § 247 BGB (Deutsche Bundesbank). Neuer Wert jeweils zum 1.1. und 1.7.:
  // in rechnerportal/einstellungen.json unter "basiszins" ergänzen, der Build trägt ihn hier ein.
  let BASISZINS = [];

  const R = {};

  R.stundensatz = v => {
    const kosten = v.einkommen + v.loehne + v.raum + v.fahrzeug + v.sonst;
    const std = v.personen * v.tage * v.stunden * v.quote / 100;
    if (std <= 0) return { fehler: "Bitte Personen, Tage, Stunden und Anteil größer als 0 eintragen." };
    const basis = kosten / std, empf = basis * (1 + v.gewinn / 100);
    return {
      kosten: eur(basis), empf: eur(empf), brutto: eur(empf * 1.19),
      info: `Grundlage: ${eur(kosten)} Kosten pro Jahr, ${zahl(Math.round(std), 0)} verrechenbare Stunden.`,
      _werte: { basis, empf },
    };
  };

  R.angebot = v => {
    const lohn = v.stunden * v.satz;
    const material = v.material * (1 + v.aufschlag / 100);
    const netto = lohn + material + v.anfahrt;
    return {
      lohn: eur(lohn), material: eur(material), netto: eur(netto), brutto: eur(netto * (1 + v.mwst / 100)),
      _werte: { netto },
    };
  };

  R.anfahrt = v => {
    const km = v.km * (v.hinrueck ? 2 : 1);
    const fahrzeug = km * v.kmsatz;
    const zeit = (v.minuten * (v.hinrueck ? 2 : 1)) / 60 * v.satz;
    const netto = fahrzeug + zeit;
    return { fahrzeug: eur(fahrzeug), zeit: eur(zeit), netto: eur(netto), brutto: eur(netto * 1.19), _werte: { netto } };
  };

  R.mwst = v => {
    const f = 1 + v.satz / 100;
    const netto = v.richtung === "brutto" ? v.betrag / f : v.betrag;
    const brutto = netto * f;
    return { netto: eur(netto), steuer: eur(brutto - netto), brutto: eur(brutto), _werte: { netto, brutto } };
  };

  R.aufschlag = v => {
    const vk = v.einkauf * (1 + v.aufschlag / 100);
    const marge = vk > 0 ? (vk - v.einkauf) / vk * 100 : 0;
    return { vk: eur(vk), brutto: eur(vk * 1.19), gewinn: eur(vk - v.einkauf), marge: zahl(marge, 1) + " %", _werte: { vk, marge } };
  };

  R.skonto = v => {
    const ersparnis = v.betrag * v.skonto / 100;
    const tage = v.ziel - v.skontotage;
    if (tage <= 0 || v.skonto >= 100) return { fehler: "Zahlungsziel muss länger als die Skontofrist sein." };
    const jahreszins = v.skonto / (100 - v.skonto) * 360 / tage * 100;
    return {
      ersparnis: eur(ersparnis), zahlbetrag: eur(v.betrag - ersparnis), jahreszins: zahl(jahreszins, 1) + " %",
      info: jahreszins > 10
        ? "Skonto ziehen lohnt sich fast immer: selbst ein Dispokredit ist meist günstiger als dieser Zins."
        : "Der Vorteil ist gering. Skonto lohnt sich vor allem, wenn das Geld ohnehin auf dem Konto liegt.",
      _werte: { ersparnis, jahreszins },
    };
  };

  // Verzugszinsen tageweise nach Halbjahres-Basiszinssatz (Methode act/365).
  R.verzug = v => {
    const von = new Date(v.faellig + "T00:00:00Z"), bis = new Date(v.zahlung + "T00:00:00Z");
    if (isNaN(von) || isNaN(bis) || bis <= von) return { fehler: "Bitte ein Zahlungsdatum nach dem Verzugsbeginn wählen." };
    const plus = v.art === "b2b" ? 9 : 5;
    let zinsen = 0, tage = 0, unbekannt = false;
    for (let d = new Date(von); d < bis; d.setUTCDate(d.getUTCDate() + 1)) {
      const iso = d.toISOString().slice(0, 10);
      let satz = null;
      for (const [ab, wert] of BASISZINS) if (iso >= ab) satz = wert;
      if (satz === null) { unbekannt = true; continue; }
      if (BASISZINS.length && iso >= naechsterStichtag(BASISZINS[BASISZINS.length - 1][0])) unbekannt = true;
      zinsen += v.betrag * (satz + plus) / 100 / 365;
      tage++;
    }
    const pauschale = v.art === "b2b" ? 40 : 0;
    const aktuell = BASISZINS.length ? BASISZINS[BASISZINS.length - 1][1] : 0;
    return {
      tage: zahl(tage, 0), zinsen: eur(zinsen), pauschale: eur(pauschale), gesamt: eur(v.betrag + zinsen + pauschale),
      info: (unbekannt ? "Hinweis: Für einen Teil des Zeitraums ist noch kein Basiszinssatz hinterlegt, mit dem letzten bekannten Wert gerechnet. " : "")
        + `Zinssatz: Basiszinssatz (zuletzt ${zahl(aktuell)} %) plus ${plus} Prozentpunkte.`,
      _werte: { zinsen, tage },
    };
  };
  function naechsterStichtag(ab) {
    const [j, m] = ab.split("-").map(Number);
    return m < 7 ? `${j}-07-01` : `${j + 1}-01-01`;
  }

  R.farbe = v => {
    const flaeche = pos(v.flaeche - v.abzug);
    const liter = flaeche * v.anstriche / v.ergiebigkeit * (1 + v.reserve / 100);
    const eimer = Math.ceil(liter / v.eimer);
    return { flaeche: zahl(flaeche) + " m²", liter: zahl(liter, 1) + " l", eimer: `${eimer} × ${zahl(v.eimer)} l`, _werte: { liter, eimer } };
  };

  R.wandflaeche = v => {
    const wand = 2 * (v.laenge + v.breite) * v.hoehe - v.abzug;
    const decke = v.laenge * v.breite;
    return { wand: zahl(pos(wand)) + " m²", decke: zahl(decke) + " m²", gesamt: zahl(pos(wand) + decke) + " m²", _werte: { wand, decke } };
  };

  R.fliesen = v => {
    const bedarf = v.flaeche * (1 + v.verschnitt / 100);
    const pakete = Math.ceil(bedarf / v.paket);
    const kleber = v.flaeche * v.kleber;
    return {
      bedarf: zahl(bedarf) + " m²", pakete: `${pakete} Pakete`, kleber: zahl(kleber, 0) + " kg",
      info: `Gekauft werden ${zahl(pakete * v.paket)} m². Kleber: ${Math.ceil(kleber / 25)} Sack à 25 kg.`,
      _werte: { bedarf, pakete, kleber },
    };
  };

  R.laminat = v => {
    const bedarf = v.flaeche * (1 + v.verschnitt / 100);
    const pakete = Math.ceil(bedarf / v.paket);
    const leiste = pos(v.umfang - v.tueren);
    return {
      bedarf: zahl(bedarf) + " m²", pakete: `${pakete} Pakete`, leiste: zahl(leiste, 1) + " m",
      info: `Sockelleisten à 2,4 m: ${Math.ceil(leiste * 1.05 / 2.4)} Stück (mit 5 % Verschnitt).`,
      _werte: { bedarf, pakete },
    };
  };

  R.tapete = v => {
    const hoehe = v.hoehe + v.rapport / 100;
    const bahnenProRolle = Math.floor(v.rollenlaenge / hoehe);
    if (bahnenProRolle < 1) return { fehler: "Die Rolle ist kürzer als eine Bahn. Bitte Werte prüfen." };
    const bahnen = Math.ceil(pos(v.umfang - v.abzug) / v.rollenbreite);
    const rollen = Math.ceil(bahnen / bahnenProRolle);
    return { bahnen: `${bahnen} Bahnen`, proRolle: `${bahnenProRolle} Bahnen`, rollen: `${rollen} Rollen`, _werte: { bahnen, rollen } };
  };

  R.estrich = v => {
    const kg = v.flaeche * v.dicke * v.kgprocm;
    const saecke = Math.ceil(kg / v.sack);
    return { volumen: zahl(v.flaeche * v.dicke / 100, 2) + " m³", kg: zahl(kg, 0) + " kg", saecke: `${saecke} Säcke`, _werte: { kg, saecke } };
  };

  R.beton = v => {
    const m3 = v.laenge * v.breite * v.hoehe * v.anzahl;
    const saecke = Math.ceil(m3 * 1000 / v.ergiebigkeit);
    return { m3: zahl(m3, 3) + " m³", saecke: `${saecke} Säcke`, tonnen: zahl(m3 * 2.3, 2) + " t", _werte: { m3, saecke } };
  };

  R.pflaster = v => {
    const steine = v.flaeche * (1 + v.verschnitt / 100);
    const bettung = v.flaeche * v.bettung / 100;
    const tragschicht = v.flaeche * v.tragschicht / 100;
    return {
      steine: zahl(steine) + " m²", bettung: zahl(bettung, 2) + " m³", tragschicht: zahl(tragschicht, 2) + " m³",
      info: `Ungefähr ${zahl(bettung * 1.6, 1)} t Splitt und ${zahl(tragschicht * 1.9, 1)} t Schotter (Schüttdichte geschätzt).`,
      _werte: { steine, bettung, tragschicht },
    };
  };

  function lesen(form) {
    const v = {};
    form.querySelectorAll("input, select").forEach(e => {
      if (e.type === "checkbox") v[e.name] = e.checked;
      else if (e.type === "date" || e.tagName === "SELECT" && isNaN(parseFloat(e.value))) v[e.name] = e.value;
      else { const n = parseFloat(String(e.value).replace(",", ".")); v[e.name] = isNaN(n) ? 0 : n; }
    });
    return v;
  }

  function binden() {
    const daten = document.getElementById("basiszins");
    if (daten) BASISZINS = JSON.parse(daten.textContent);
    document.querySelectorAll("form[data-rechner]").forEach(form => {
      const f = R[form.dataset.rechner];
      const box = form.closest(".rechner");
      const los = () => {
        const r = f(lesen(form));
        const fehler = box.querySelector("[data-out=fehler]");
        if (fehler) { fehler.textContent = r.fehler || ""; fehler.hidden = !r.fehler; }
        box.querySelectorAll("[data-out]").forEach(e => {
          if (e.dataset.out !== "fehler") e.textContent = r.fehler ? "–" : (r[e.dataset.out] ?? "");
        });
      };
      form.addEventListener("input", los);
      form.addEventListener("submit", e => e.preventDefault());
      los();
    });
  }

  if (typeof module !== "undefined") module.exports = { R, setBasiszins: b => { BASISZINS = b; } };
  else document.addEventListener("DOMContentLoaded", binden);
})();
