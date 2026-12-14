// EINZIGE Stelle, die vor dem Start angepasst werden muss.
// KAUFLINK: Bestell-Link von Digistore24 (oder Stripe Payment Link / Lemon Squeezy).
// Solange er leer ist, zeigt die Seite "Bald verfügbar" statt eines Kauf-Buttons.
window.SHOP = {
  KAUFLINK: "",
  PREIS: "39 €",
  PREIS_ALT: "",            // z. B. "59 €" für einen Einführungspreis
  BETREIBER: "[Ihr Name / Firma]",
  KONTAKT: "[kontakt@ihre-domain.de]",
};
document.addEventListener("DOMContentLoaded", () => {
  const s = window.SHOP;
  document.querySelectorAll("[data-preis]").forEach(e => e.textContent = s.PREIS);
  document.querySelectorAll("[data-preis-alt]").forEach(e => { e.textContent = s.PREIS_ALT; e.hidden = !s.PREIS_ALT; });
  document.querySelectorAll("[data-kontakt]").forEach(e => e.textContent = s.KONTAKT);
  document.querySelectorAll("[data-betreiber]").forEach(e => e.textContent = s.BETREIBER);
  document.querySelectorAll("a[data-kauf]").forEach(a => {
    if (s.KAUFLINK) { a.href = s.KAUFLINK; a.rel = "nofollow"; }
    else { a.removeAttribute("href"); a.textContent = "Bald verfügbar"; a.classList.add("ghost"); }
  });
});
