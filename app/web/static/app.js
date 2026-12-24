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
