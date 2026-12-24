const show = (dot, state, text) => { dot.className = 'dot ' + state; dot.textContent = text; };
const dots = document.querySelectorAll('.dot'), village = document.getElementById('village');
async function look() {
  if (document.hidden || !dots.length) return;
  try {
    const reply = await fetch('/status?mark=' + village.dataset.mark);
    if (reply.status === 401) return location.reload();
    if (!reply.ok) throw new Error();
    const now = await reply.json();
    if (now.village) { village.innerHTML = now.village; village.dataset.mark = now.mark; }
    village.classList.remove('old');
    dots.forEach(d => d.dataset.app in now.apps && (now.apps[d.dataset.app] ? show(d, 'up', 'Online') : show(d, 'off', 'Not answering')));
  } catch { village.classList.add('old'); dots.forEach(d => show(d, '', 'Unknown')); }
}
look();
setInterval(look, 30000);
document.addEventListener('visibilitychange', () => { document.body.classList.toggle('away', document.hidden); look(); });
document.querySelectorAll('[data-ask]').forEach(f => f.addEventListener('submit', ev => { if (!confirm(f.dataset.ask)) ev.preventDefault(); }));
