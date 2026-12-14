# Vertriebsmappe Auftragsassistent

Ziel für die ersten 30 Tage: **3 zahlende Kunden.** Danach weißt du, ob das Angebot trägt.
Das hier ist keine Rechtsberatung. Bei Unsicherheit die IHK fragen, die Erstberatung ist für Mitglieder kostenlos.

## Wichtig: Kalte Anrufe und E-Mails sind tabu

- **Werbe-E-Mails** an Firmen brauchen vorher eine ausdrückliche Einwilligung (§ 7 UWG).
- **Werbeanrufe:** Laut einem aktuellen EuGH-Urteil sind Einzelunternehmer und Selbstständige wie
  Verbraucher geschützt. Ein Anruf braucht also ihre ausdrückliche Einwilligung, und die meisten
  Handwerksbetriebe sind Einzelunternehmen. Bei GmbHs ist die Lage unklar.
  ([Rose & Partner, 12/2026](https://www.rosepartner.de/blog/eugh-kippt-b2b-privileg-bei-werbeanrufen.html))
- **Also:** Brief, persönlicher Besuch, Empfehlungen, Netzwerke und Anzeigen. Anrufen erst, wenn der Betrieb
  sich gemeldet oder zugestimmt hat. Wer „keine Werbung“ sagt, kommt in der Liste auf „gesperrt“.

## Wen ansprechen

Handwerksbetriebe mit **5–30 Mitarbeitenden** in deiner Region, die
1. eine eigene Website mit Kontaktformular oder E-Mail-Adresse haben,
2. viele Anfragen von Privatkunden bekommen: Sanitär/Heizung (Wärmepumpen!), Elektro/PV, Dach, Maler, Garten,
3. bei Google viele Bewertungen haben. Das heißt, sie bekommen viele Anfragen und haben wenig Zeit.

Recherche über Google Maps („Sanitär [Ort]“). Trage die Betriebe in [`kundenliste.csv`](kundenliste.csv) ein
(lässt sich mit Excel oder LibreOffice öffnen). Für den Anfang reichen 40 Betriebe.

## Die vier Kanäle

| Kanal | Aufwand | Erwartung |
|---|---|---|
| **Brief + Besuch** (Brief schicken, eine Woche später vorbeischauen) | 1 € Porto + 30 Min. je Betrieb | Der wirksamste Weg am Anfang |
| **Web-Agenturen als Partner** (die bauen Handwerker-Websites) | wenige Gespräche | Agentur verkauft weiter, du gibst 20–30 % Provision auf die Monatsgebühr |
| **Innung, Kreishandwerkerschaft, Unternehmer-Stammtisch, BNI** | Abende | Vertrauen und Empfehlungen |
| **Google Ads** auf z. B. „Anfragen Handwerker automatisieren“ | ab ca. 10 €/Tag | Erst testen, wenn das Angebot bei 3 Kunden funktioniert |

## Brief (eine Seite, mit echter Unterschrift)

> Sehr geehrte/r Frau/Herr [Name],
>
> ich habe gesehen, dass Sie bei Google [38] Bewertungen mit [4,6] Sternen haben. Glückwunsch, das schaffen wenige.
> Viele Betriebe mit so vielen Anfragen erzählen mir dasselbe: Abends sitzt man noch an E-Mails, und wer zwei Tage
> wartet, ruft den nächsten Betrieb an.
>
> Ich habe dafür einen Assistenten gebaut. Er beantwortet Anfragen von Ihrer Website in Minuten, fragt fehlende Infos
> wie Raumgröße oder Heizungstyp nach und schickt Ihnen Notfälle sofort aufs Handy. Sie entscheiden, was rausgeht.
>
> Ausprobieren können Sie es hier: **[deine-domain.de/demo]**. Ich komme in den nächsten Tagen kurz vorbei
> und zeige es Ihnen in 10 Minuten an Ihren eigenen Leistungen. Wenn Ihnen das nicht passt, genügt eine kurze Nachricht an
> [E-Mail/Telefon].
>
> Mit freundlichen Grüßen, [Name]

Den Brief kannst du drucken oder über den Online-Brief der Deutschen Post verschicken.

## Besuch (10 Minuten)

1. **Einstieg:** „Ich hatte Ihnen letzte Woche einen Brief geschickt, wegen der Anfragen über Ihre Website.
   Haben Sie 10 Minuten, oder passt ein anderer Tag besser?“
2. **Frage statt Pitch:** „Wie viele Anfragen kommen pro Woche rein? Wer beantwortet die, und wann?“
   „Wie oft fragen Sie Raumgröße, Fotos oder Baujahr nach?“ Dann zuhören.
3. **Demo auf dem Handy** (`/demo`): Gib *seine* typische Anfrage ein, zum Beispiel „Rohrbruch“ und dann „Badsanierung“.
4. **Rechnung:** „Wenn dadurch im Monat ein Auftrag mehr reinkommt, sind das bei Ihnen wie viel Euro?“
   (Eine Badsanierung bringt 10.000 €+, der Assistent kostet 149 €.)
5. **Abschluss:** „Ich richte das für die ersten 3 Betriebe zum halben Einrichtungspreis ein. Dafür hätte ich gern
   nach 2 Monaten Ihre ehrliche Meinung als Referenz. Wollen wir das machen?“

## Einwände

| Einwand | Antwort |
|---|---|
| „Ich hab keine Zeit dafür.“ | „Genau deshalb. Die Einrichtung mache ich, Sie geben mir nur Ihre Preise und Leistungen, 20 Minuten.“ |
| „KI schreibt Unsinn.“ | „Sie sehen jeden Entwurf vorher und schicken nur ab, was passt. Preise nennt er nur aus Ihrer Liste.“ |
| „Wir haben genug Aufträge.“ | „Dann sortiert er für Sie aus: Was passt ins Gebiet, was ist lukrativ, was ist ein Notfall.“ |
| „Zu teuer.“ | „Monatlich kündbar. Wenn nach 3 Monaten kein zusätzlicher Auftrag dabei war, kündigen Sie.“ |
| „Datenschutz?“ | „Server in Deutschland, Auftragsverarbeitungsvertrag ist dabei, keine Cookies, kein Tracking.“ |

## Nach der Zusage

1. Leistungen, Preisspannen, typische Rückfragen, PLZ-Gebiet und Notdienst-Nummer aufschreiben.
2. Auf dem Server: `sudo bash /opt/auftragsassistent/code/auftragsassistent/deploy/neuer_kunde.sh <kurzname>`.
   Das Skript gibt den Einbettungs-Code, den Kunden-Link und das Push-Topic aus.
3. Rechnung schreiben (z. B. mit einem kostenlosen Rechnungsprogramm). Bei Kleinunternehmer-Hinweis § 19 UStG.
4. **Auftragsverarbeitungsvertrag** mit dem Kunden schließen. Muster gibt es bei der IHK oder beim
   Bitkom. Anthropic und den Hoster als Unterauftragsverarbeiter nennen.
5. Nach 2 Wochen nachfragen: Was nervt? Was fehlt? Daraus wird das nächste Feature.
