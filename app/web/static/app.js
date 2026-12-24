/* Keeps the page current while someone is looking, and never lets an old page pass for a fresh one. */
const lost = document.getElementById('lost'), live = document.getElementById('live');
if (live) {
  let last = Date.now();
  const ask = () => { if (!document.hidden && !live.querySelector('details[open]')) document.body.dispatchEvent(new Event('tick')); };
  const judge = () => {
    const old = Date.now() - last > 45000 && !live.querySelector('details[open]');
    lost.hidden = !old; document.body.classList.toggle('old', old);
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

/* Quick search: the button, or Ctrl+K. */
const box = document.getElementById('search'), find = document.getElementById('find');
if (box && find) {
  const input = box.querySelector('input'), list = box.querySelector('ul'), none = document.getElementById('search-none');
  let all = [], at = 0;
  const plain = s => s.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
  const point = n => {
    const rows = [...list.children];
    at = Math.max(0, Math.min(n, rows.length - 1));
    rows.forEach((r, i) => r.setAttribute('aria-selected', i === at));
    if (rows[at]) { input.setAttribute('aria-activedescendant', rows[at].id); rows[at].scrollIntoView({ block: 'nearest' }); }
    else input.removeAttribute('aria-activedescendant');
  };
  const draw = () => {
    const words = plain(input.value).split(/\s+/).filter(Boolean);
    const found = all.filter(x => words.every(w => plain(`${x.name} ${x.about}`).includes(w))).slice(0, 12);
    list.replaceChildren(...found.map((x, i) => {
      const row = document.createElement('li'), link = document.createElement('a'), about = document.createElement('span');
      row.id = `found-${i}`; row.setAttribute('role', 'option'); link.href = x.url; link.tabIndex = -1; link.textContent = x.name; about.className = 'hint'; about.textContent = x.about;
      link.append(' ', about); row.append(link); return row;
    }));
    none.hidden = found.length > 0; point(0);
  };
  const open = async () => {
    if (box.open) return;
    input.value = ''; list.replaceChildren(); none.hidden = true; box.showModal();
    try { all = await (await fetch('/search.json', { cache: 'no-store' })).json(); draw(); } catch { all = []; }
  };
  find.hidden = false; find.addEventListener('click', open);
  document.addEventListener('keydown', e => { if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'k') { e.preventDefault(); open(); } });
  input.addEventListener('input', draw);
  input.addEventListener('keydown', e => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); point(at + (e.key === 'ArrowDown' ? 1 : -1)); }
    if (e.key === 'Enter') list.children[at]?.querySelector('a').click();
  });
  box.addEventListener('click', e => { if (e.target === box || e.target.closest('a')) box.close(); });
}

/* Copy buttons. Without https a browser has no clipboard, so select the text as a second best. */
for (const b of document.querySelectorAll('[data-copy]')) {
  b.hidden = false;
  b.addEventListener('click', async () => {
    try { await navigator.clipboard.writeText(b.dataset.copy); b.textContent = b.dataset.done; }
    catch {
      const r = document.createRange(); r.selectNodeContents(b.previousElementSibling); getSelection().removeAllRanges(); getSelection().addRange(r);
      if (document.execCommand('copy')) b.textContent = b.dataset.done;
    }
  });
}

/* Charts: point at a moment to read its value. The table below each chart has the numbers too. */
const reading = e => {
  const plot = e.target.closest?.('.plot'); if (!plot) return;
  const points = plot.points ??= JSON.parse(plot.dataset.points), svg = plot.querySelector('svg'), here = plot.querySelector('.here'), tip = plot.querySelector('.tip');
  const box = svg.getBoundingClientRect(), x = (e.clientX - box.left) / box.width * 640;
  const p = points.reduce((a, b) => Math.abs(b[0] - x) < Math.abs(a[0] - x) ? b : a);
  here.removeAttribute('hidden'); here.querySelector('path').setAttribute('transform', `translate(${p[0]})`);
  const dot = here.querySelector('circle'); dot.setAttribute('cx', p[0]); dot.setAttribute('cy', p[1]);
  tip.hidden = false; tip.textContent = `${p[3]} · ${p[2]}`;
  tip.style.left = `${Math.min(Math.max(p[0] / 640 * box.width - tip.offsetWidth / 2, 0), box.width - tip.offsetWidth)}px`;
};
document.addEventListener('pointermove', reading); document.addEventListener('pointerdown', reading);
document.addEventListener('pointerout', e => {
  const plot = e.target.closest?.('.plot');
  if (plot && !plot.contains(e.relatedTarget)) { plot.querySelector('.here').setAttribute('hidden', ''); plot.querySelector('.tip').hidden = true; }
});

/* The village: animations rest while nobody looks, and pointing at a building shows its name. */
document.addEventListener('visibilitychange', () => document.documentElement.classList.toggle('away', document.hidden));
const near = e => {
  const n = e.target.closest?.('.b')?.dataset.n;
  for (const x of document.querySelectorAll('.name.near')) x.classList.remove('near');
  if (n) for (const x of document.querySelectorAll(`.name[data-n="${n}"]`)) x.classList.add('near');
};
if (document.getElementById('scene')) document.addEventListener('pointerover', near);

/* Wall mode has no controls: a tap anywhere switches full screen on and off. */
if (document.body.classList.contains('wall')) {
  setTimeout(() => { document.getElementById('wall-hint').hidden = true; }, 8000);
  document.addEventListener('click', () => (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen?.())?.catch(() => {}));
}
