// Kleine Helfer: Text kopieren, Sicherheitsabfragen, Laufstatus aktualisieren
document.addEventListener('click', async (e) => {
  const btn = e.target.closest('[data-copy]');
  if (btn) {
    e.preventDefault();
    const src = document.querySelector(btn.dataset.copy);
    const text = src ? (src.value ?? src.textContent) : '';
    try {
      await navigator.clipboard.writeText(text);
      const old = btn.textContent;
      btn.textContent = 'Kopiert ✓';
      setTimeout(() => { btn.textContent = old; }, 1800);
    } catch (_) {
      if (src && src.select) { src.select(); }
    }
  }
});
document.addEventListener('submit', (e) => {
  const msg = e.target.dataset.confirm;
  if (msg && !window.confirm(msg)) { e.preventDefault(); }
});
// Während ein Suchlauf läuft, Seite "Suchläufe" alle 15 s neu laden
if (document.body.dataset.reload) {
  setTimeout(() => window.location.reload(), Number(document.body.dataset.reload) * 1000);
}
// Händler-Auswahl: alle an/aus
const all = document.getElementById('alle-haendler');
if (all) {
  all.addEventListener('change', () => {
    document.querySelectorAll('input[name=dealer]').forEach((c) => { c.checked = all.checked; });
  });
}
// mailto-Link mit den aktuell eingegebenen Werten öffnen
document.addEventListener('click', (e) => {
  const a = e.target.closest('[data-mailto]');
  if (!a) return;
  const v = (id) => encodeURIComponent((document.getElementById(id) || {}).value || '');
  a.href = `mailto:${v('to').replace('%40', '@')}?subject=${v('subject')}&body=${v('body')}`;
});
