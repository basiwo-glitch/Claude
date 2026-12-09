// Prüft die Rechenlogik. Aufruf: node rechnerportal/tests/rechner_test.js
const assert = require("assert");
const { R, setBasiszins } = require("../vorlage/rechner.js");
const nah = (a, b, tol = 0.01) => assert.ok(Math.abs(a - b) <= tol, `${a} != ${b}`);

let r = R.stundensatz({ einkommen: 60000, loehne: 0, raum: 6000, fahrzeug: 9000, sonst: 13500, personen: 1, tage: 205, stunden: 8, quote: 70, gewinn: 10 });
nah(r._werte.basis, 88500 / 1148);
nah(r._werte.empf, 88500 / 1148 * 1.1);
assert.ok(R.stundensatz({ einkommen: 1, loehne: 0, raum: 0, fahrzeug: 0, sonst: 0, personen: 0, tage: 1, stunden: 1, quote: 1, gewinn: 0 }).fehler);

nah(R.angebot({ stunden: 10, satz: 60, material: 100, aufschlag: 20, anfahrt: 30, mwst: 19 })._werte.netto, 750);
nah(R.anfahrt({ km: 10, minuten: 15, kmsatz: 0.5, satz: 60, hinrueck: true })._werte.netto, 10 + 30);
nah(R.mwst({ betrag: 119, richtung: "brutto", satz: 19 })._werte.netto, 100);
nah(R.mwst({ betrag: 100, richtung: "netto", satz: 7 })._werte.brutto, 107);
nah(R.aufschlag({ einkauf: 100, aufschlag: 25 })._werte.marge, 20);
nah(R.skonto({ betrag: 1000, skonto: 2, skontotage: 10, ziel: 30 })._werte.jahreszins, 36.73);

setBasiszins([["2026-01-01", 1.27], ["2026-07-01", 1.52]]);
// 1.6.–1.8.2026: 30 Tage zu 10,27 %, 31 Tage zu 10,52 % (B2B)
r = R.verzug({ betrag: 10000, faellig: "2026-06-01", zahlung: "2026-08-01", art: "b2b" });
assert.strictEqual(r._werte.tage, 61);
nah(r._werte.zinsen, 10000 * (0.1027 * 30 + 0.1052 * 31) / 365);
assert.ok(R.verzug({ betrag: 1, faellig: "2026-08-01", zahlung: "2026-07-01", art: "b2c" }).fehler);

nah(R.farbe({ flaeche: 74, abzug: 4, anstriche: 2, ergiebigkeit: 7, reserve: 0, eimer: 10 })._werte.liter, 20);
assert.strictEqual(R.farbe({ flaeche: 74, abzug: 4, anstriche: 2, ergiebigkeit: 7, reserve: 0, eimer: 10 })._werte.eimer, 2);
nah(R.wandflaeche({ laenge: 5, breite: 4, hoehe: 2.5, abzug: 4 })._werte.wand, 41);
assert.strictEqual(R.fliesen({ flaeche: 12, verschnitt: 10, paket: 1.44, kleber: 4 })._werte.pakete, 10);
assert.strictEqual(R.laminat({ flaeche: 20, verschnitt: 8, paket: 2.22, umfang: 18, tueren: 0.9 })._werte.pakete, 10);
// 2,5 m Höhe, 10,05 m Rolle -> 4 Bahnen/Rolle; 16 m / 0,53 -> 31 Bahnen -> 8 Rollen
assert.strictEqual(R.tapete({ umfang: 18, hoehe: 2.5, abzug: 2, rollenbreite: 0.53, rollenlaenge: 10.05, rapport: 0 })._werte.rollen, 8);
assert.strictEqual(R.estrich({ flaeche: 15, dicke: 5, kgprocm: 20, sack: 40 })._werte.saecke, 38);
nah(R.beton({ laenge: 0.4, breite: 0.4, hoehe: 0.8, anzahl: 4, ergiebigkeit: 18 })._werte.m3, 0.512);
nah(R.pflaster({ flaeche: 40, verschnitt: 5, bettung: 4, tragschicht: 20 })._werte.tragschicht, 8);
console.log("rechner.js: alle Prüfungen bestanden");
