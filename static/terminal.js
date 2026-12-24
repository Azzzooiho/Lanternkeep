// The terminal page: shows what the server says, and sends what you type.
import { Terminal } from './xterm.mjs';
import { FitAddon } from './xterm-fit.mjs';

const box = document.getElementById('screen'), over = document.getElementById('over'), why = document.getElementById('why');
const term = new Terminal({
  fontFamily: 'ui-monospace, "SF Mono", "Cascadia Mono", Menlo, Consolas, "DejaVu Sans Mono", monospace', fontSize: innerWidth < 500 ? 13 : 15, cursorBlink: !matchMedia('(prefers-reduced-motion: reduce)').matches, scrollback: 5000,
  theme: { background: '#140a07', foreground: '#fbe9d2', cursor: '#f58b3c', cursorAccent: '#140a07', selectionBackground: '#6b3d24', black: '#3a2117', red: '#f87171', green: '#8fd18a', yellow: '#fbbf24', blue: '#93b4f5', magenta: '#d8a1e6', cyan: '#86d3cf', white: '#fbe9d2',
    brightBlack: '#a58a76', brightRed: '#fca5a5', brightGreen: '#b4e6a8', brightYellow: '#fcd34d', brightBlue: '#bfd3fb', brightMagenta: '#ecc4f5', brightCyan: '#b3ebe6', brightWhite: '#fffaf1' },
});
const fit = new FitAddon(), text = new TextEncoder();
term.loadAddon(fit);
term.open(box);
let line = null;

const send = data => { if (line?.readyState === 1) line.send(data); };
const type = data => { const bytes = text.encode(data); for (let i = 0; i < bytes.length; i += 8192) send(bytes.subarray(i, i + 8192)); };
const size = () => send(`${term.rows} ${term.cols}`);

function connect() {
  over.hidden = true;
  term.reset();
  fit.fit();
  const mine = line = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/terminal/line`);
  let opened = false;
  mine.binaryType = 'arraybuffer';
  mine.onopen = () => { opened = true; size(); term.focus(); };
  mine.onmessage = ev => term.write(new Uint8Array(ev.data));
  mine.onclose = ev => {
    why.textContent = ev.reason || (opened ? 'The terminal is closed.' : "The terminal can't be reached. Is the hub still running?");
    over.hidden = false;
    over.querySelector('button').focus();
  };
}
term.onData(type);
term.onResize(size);
new ResizeObserver(() => fit.fit()).observe(box);
over.querySelector('button').addEventListener('click', connect);
for (const key of document.querySelectorAll('[data-key]')) {
  key.addEventListener('click', () => { type(JSON.parse(`"${key.dataset.key}"`)); term.focus(); });
}
addEventListener('beforeunload', ev => { if (line?.readyState === 1 && term.buffer.active.baseY + term.buffer.active.cursorY > 8) ev.preventDefault(); });
connect();
