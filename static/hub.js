const show = (dot, state, text) => { dot.className = 'dot ' + state; dot.textContent = text; };
const dots = document.querySelectorAll('.dot');
async function look() {
  if (document.hidden || !dots.length) return;
  try {
    const reply = await fetch('/status');
    if (reply.status === 401) return location.reload();
    if (!reply.ok) throw new Error();
    const now = await reply.json();
    dots.forEach(d => d.dataset.app in now && (now[d.dataset.app] ? show(d, 'up', 'Online') : show(d, 'off', 'Not answering')));
  } catch { dots.forEach(d => show(d, '', 'Unknown')); }
}
look();
setInterval(look, 30000);
document.addEventListener('visibilitychange', look);
document.querySelectorAll('[data-ask]').forEach(f => f.addEventListener('submit', ev => { if (!confirm(f.dataset.ask)) ev.preventDefault(); }));
