/* Keeps the page current while someone is looking, and never lets an old page pass for a fresh one. */
const lost = document.getElementById('lost'), live = document.getElementById('live');
if (live) {
  let last = Date.now();
  const ask = () => { if (!document.hidden && !live.querySelector('details[open]')) document.body.dispatchEvent(new Event('tick')); };
  const judge = () => {
    const old = Date.now() - last > 45000 && !live.querySelector('details[open]');
    lost.hidden = !old; live.classList.toggle('old', old);
    if (old) lost.querySelector('span').textContent = new Date(last).toLocaleTimeString();
  };
  document.body.addEventListener('htmx:afterRequest', e => { if (e.detail.successful) last = Date.now(); judge(); });
  document.addEventListener('visibilitychange', () => { ask(); setTimeout(judge, 3000); });
  setInterval(() => { ask(); if (!document.hidden) judge(); }, 10000);
  if (live.querySelector('.is-unknown')) setTimeout(ask, 1500);
}
document.getElementById('link')?.addEventListener('focus', e => e.target.select());

/* While an update runs, this server goes away for a moment. Keep asking, then show how it ended. */
const updating = document.getElementById('updating');
if (updating) {
  const words = document.getElementById('progress'), started = Date.now();
  const look = async () => {
    try {
      const reply = await fetch('/about/progress', { cache: 'no-store', redirect: 'manual' });
      if (!reply.ok) throw new Error();
      const state = await reply.json();
      if (!state.busy) { location.replace('/about'); return; }
      words.textContent = state.words;
    } catch { words.textContent = Date.now() - started > 300000 ? updating.dataset.long : updating.dataset.away; }
    setTimeout(look, 2000);
  };
  setTimeout(look, 1500);
}
