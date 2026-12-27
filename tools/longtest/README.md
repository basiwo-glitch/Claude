# Langzeittest nachrechnen

Forschungs-Skripte zu `docs/langzeittest-2026-12.md`. Sie gehören nicht zum laufenden Bot.

1. Daten: `git clone --depth 1 --filter=blob:none --no-checkout https://github.com/znxn7717/freqtrade_hyperliquid_download-data /tmp/hl/d`,
   dann per sparse-checkout nur 15m/1h/4h/1d der Coins aus `coins.txt` holen (ca. 150 MB).
2. Ordner nach `/tmp/lab` kopieren, `gcc -O3 -shared -fPIC -o rp.so rp.c -lm`
3. `python3 gen.py` (alle Regeln und Parameter), `wf.py` und `wf2.py` (Selbst-Optimierung Woche für Woche),
   `cand.py` (langsame Regeln, nur bis Juni 2026), `port.py` (Konto-Simulation), `fine.py` (Ausstiege auf 15m/1h),
   `e2e.py 2026-09-01` (der echte Bot-Code auf der Kurshistorie)
