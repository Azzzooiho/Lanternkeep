const show = (dot, state, text) => { dot.className = 'dot ' + state; dot.textContent = text; };
const dots = document.querySelectorAll('.dot'), village = document.getElementById('village');
/* The houses rise from the ground once, when you open the page. */
if (village) { village.classList.add('arrive'); setTimeout(() => village.classList.remove('arrive'), 1600); }

/* A few words under the village, for the time of day where you are. */
const hello = document.getElementById('hello'), news = document.getElementById('news');
function tell(apps) {
  const hour = new Date().getHours(), all = Object.values(apps).length;
  const asleep = [...dots].filter(d => apps[d.dataset.app] === false).map(d => d.parentElement.querySelector('.name').textContent);
  hello.textContent = hour < 5 ? 'Still up?' : hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening';
  const words = !all ? 'The fire is lit. Add your first app to build a house.' : !asleep.length ? 'The fire is burning, and all your apps are awake.'
    : asleep.length === 1 ? `${asleep[0]} isn't answering.` : asleep.length === all ? "None of your apps are answering. Is the server or the network off?" : `${asleep.length} of your ${all} apps aren't answering: ${asleep.join(', ')}.`;
  if (news.textContent !== words) news.textContent = words;
}
async function look() {
  if (document.hidden || !village) return;
  if (!dots.length) return tell({});
  try {
    const reply = await fetch('/status?mark=' + village.dataset.mark);
    if (reply.status === 401) return location.reload();
    if (!reply.ok) throw new Error();
    const now = await reply.json();
    if (now.village) { village.innerHTML = now.village; village.dataset.mark = now.mark; document.dispatchEvent(new Event('village')); }
    village.classList.remove('old');
    dots.forEach(d => d.dataset.app in now.apps && (now.apps[d.dataset.app] ? show(d, 'up', 'Online') : show(d, 'off', 'Not answering')));
    tell(now.apps);
  } catch { news.textContent = "This page can't reach the hub right now."; village.classList.add('old'); dots.forEach(d => show(d, '', 'Unknown')); }
}
look();
setInterval(look, 30000);
document.addEventListener('visibilitychange', () => { document.body.classList.toggle('away', document.hidden); look(); });
document.querySelectorAll('[data-ask]').forEach(f => f.addEventListener('submit', ev => { if (!confirm(f.dataset.ask)) ev.preventDefault(); }));

/* While an update runs, the hub is away for a moment. This waits and then shows how it went. */
if (document.getElementById('updating')) {
  const ask = setInterval(async () => {
    try {
      const r = await fetch('/updating/state', { cache: 'no-store', signal: AbortSignal.timeout(4000) });
      if (r.ok && await r.text() !== 'busy') { clearInterval(ask); location.reload(); }
    } catch { /* not back yet */ }
  }, 2000);
}
