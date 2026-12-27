# Langzeittest der Handelsregeln (27.12.2026)

**Anlass:** Das Hauptkonto fiel vom 14. bis 27.12.2026 von 12.007 € auf 11.152 €, die Trefferquote der neuen Trades
lag bei 37 %.

**Daten:** echte Kurse von 64 Perpetual Futures (Hyperliquid), 15m seit Februar 2025, 1h seit September 2024,
4h und 1d seit Februar 2023, bis 26.12.2026. Kosten: 0,10 % Gebühr je Seite, 0,03 bis 0,045 % Slippage je Seite,
Shorts 0,02 % Funding pro 8 h. R = Gewinn geteilt durch das Anfangsrisiko.

## 1. Die bisherigen Regeln verlieren nach Kosten

| Regel (Standardwerte) | Ø R pro Trade | Trades |
|---|---|---|
| Daytrading 15m | -0,40 | 92.980 |
| Mean Reversion 15m | -0,42 | 27.650 |
| Breakout 1h | -0,15 | 22.213 |
| Mean Reversion 1h (Dezember-Variante) | -0,14 | 4.240 |
| Momentum 1h | -0,11 | 40.310 |
| Trend 4h | -0,02 | 9.705 |

## 2. Die wöchentliche Selbst-Optimierung wählte Verlierer aus

Woche für Woche nachgespielt (April 2025 bis Dezember 2026), Ergebnis jeweils in der Folgewoche:

| Auswahlregel | Ø R in der Folgewoche |
|---|---|
| ursprüngliche Schwelle (Mittelwert ≥ 0,05 R) | -0,20 |
| mit t ≥ 1,28 (Version vom 15.12.) | -0,16 |
| 1 Jahr Historie, t ≥ 2 nach Wochen, alle Quartale positiv | -0,21 |

Grund: Trades auf vielen Coins in denselben Tagen sind fast derselbe Trade. Die Statistik sah deshalb viel sicherer
aus, als sie war. Auch strengere Schwellen helfen nicht: Gute letzte Wochen sagen hier nichts über die nächste.

## 3. Was übrig blieb: langsamer Ausbruch auf 4h

Schluss jenseits des 30-Tage-Hochs/Tiefs in Richtung des Tagestrends, Stop 2 ATR, ab +1 R nachgezogen, kein festes
Ziel. Die Regel wurde mit Daten bis Juni 2026 ausgesucht, Juli bis Dezember 2026 war unberührter Prüfzeitraum.

Ø +0,066 R bei 2.982 Trades, Trefferquote 50 %, Profit Factor 1,13. **Prüfzeitraum: -0,01 R bei 584 Trades.**

Konto-Simulation mit 0,25 bis 0,3 % Risiko pro Trade, max. 15 Positionen:

| Zeitraum | Ergebnis (0,3 %) | größter Rückgang |
|---|---|---|
| März bis Dezember 2023 | +3,7 % | 4,4 % |
| 2024 | +6,5 % | 9,1 % |
| 2025 | +15,3 % | 14,2 % |
| 1. Halbjahr 2026 | +2,6 % | 10,8 % |
| 2. Halbjahr 2026 | -1,6 % | 10,6 % |

**Grenzen:** Der Vorteil ist klein und statistisch nicht bewiesen (t = 0,9 nach Wochen). Im Prüfzeitraum war er null.
Die Regel wurde aus rund 50 Varianten ausgewählt, der wahre Wert liegt also eher tiefer. Coins, die vor Dezember 2026
eingestellt wurden, fehlen in den Daten. Mit nur 3 Plätzen (100-€-Konten) schwankt das Ergebnis sehr stark.

**Gegenprobe mit dem echten Bot-Code** (Scanner, Risk Manager, Ausführung; 1.9. bis 26.12.2026, `tools/longtest/e2e.py`):
10.000 € wurden zu 10.024 €, 181 Trades, Ø +0,02 R. Der Backtest kommt für denselben Zeitraum auf +1,2 % und +0,02 R.

## Folgen im Code

* `ACTIVE_RULES=swing:crypto`: nur diese Regel handelt. Alte Ergebnisse der Optimierung werden ignoriert.
* halbes Risiko pro Trade (Hauptkonto 0,25 %), nur Coins aus dem Test (`app/strategies/universe.py`)
* wöchentliche Selbst-Optimierung aus
* der Erwartungswert kommt aus diesem Test. Abgeschaltet wird die Regel erst bei einem statistisch klaren Verlust
  (ab 100 Trades, t ≤ -2 nach Wochen) oder durch das Drawdown-Limit von 15 %
* die Echtgeld-Ampel zählt nur Trades dieser Regel, sie beginnt also von vorn
