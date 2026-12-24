// The atmosphere: light or dark, the campfire and the sounds. The fire and its crackle come from Hearthkeep.
const snowing = new Date().getMonth() === 11; // it snows in December, and then there are no fireflies or crickets
const stillness = matchMedia('(prefers-reduced-motion: reduce)');
const keep = (key, value) => { try { localStorage.setItem(key, value); } catch { /* storage is off: it lasts until the page closes */ } };
const kept = key => { try { return localStorage.getItem(key); } catch { return null; } };

/* --- light or dark --- */

const root = document.documentElement, themeButton = document.getElementById('theme');
const deviceDark = matchMedia('(prefers-color-scheme: dark)');
const isDark = () => root.dataset.theme ? root.dataset.theme === 'dark' : deviceDark.matches;
const nameTheme = () => themeButton?.setAttribute('aria-label', isDark() ? 'Switch to day' : 'Switch to night');
themeButton?.addEventListener('click', () => { root.dataset.theme = isDark() ? 'light' : 'dark'; keep('hub.theme', root.dataset.theme); nameTheme(); mood(); });
deviceDark.addEventListener('change', () => { nameTheme(); mood(); });
nameTheme();

/* --- the campfire, drawn by the graphics chip: small, 30 pictures a second at most, and only while it can be seen --- */

const vertex = 'attribute vec2 a;void main(){gl_Position=vec4(a,0,1);}';
// r: size, t: time in seconds, p: how strongly it burns, 0 to 1.
const fragment = `precision mediump float;uniform vec2 r;uniform float t,p;
float h(vec2 v){return fract(sin(dot(v,vec2(127.1,311.7)))*43758.5453);}
float n(vec2 v){vec2 i=floor(v),f=fract(v);f=f*f*(3.-2.*f);return mix(mix(h(i),h(i+vec2(1,0)),f.x),mix(h(i+vec2(0,1)),h(i+vec2(1,1)),f.x),f.y);}
float fb(vec2 v){return n(v)*.55+n(v*2.1+3.7)*.28+n(v*4.3+9.1)*.17;}
float tongue(vec2 q,float s,float ht,float w){
  float y=q.y/ht; if(y<-.05||y>1.)return 0.;
  float k=fb(vec2(q.x*2.6+s*3.1,q.y*2.4-t*(1.25+s*.13)+s*11.));
  float x=q.x+(k-.5)*.75*y+sin(t*1.7+s*4.+y*3.2)*.05*y;
  float shape=w*pow(1.-y,.8)*(.45+.55*smoothstep(0.,.28,y));
  float d=1.-abs(x)/max(shape,.001);
  return max(d,0.)*(.62+.75*k)*smoothstep(-.05,.05,y);}
void main(){
  vec2 u=gl_FragCoord.xy/r; vec2 q=vec2((u.x-.5)*2.,u.y-.06);
  float f=0.,ht=.22+.72*p,w=.16+.2*p;
  f+=tongue(q,0.,ht,w*1.15);
  f+=tongue(q-vec2(-.26-.08*p,0.),1.,ht*.74,w*.85)*step(.12,p);
  f+=tongue(q-vec2(.27+.08*p,0.),2.,ht*.8,w*.85)*step(.12,p);
  f+=tongue(q-vec2(-.5,0.),3.,ht*.5,w*.7)*smoothstep(.3,.6,p);
  f+=tongue(q-vec2(.52,0.),4.,ht*.46,w*.7)*smoothstep(.3,.6,p);
  f*=smoothstep(.02,.16,p);
  float bed=exp(-pow(q.x/.62,4.))*exp(-pow((q.y-.02)/.07,2.))*(.35+.65*fb(vec2(q.x*9.,q.y*14.+t*.3)))*(1.15+.2*p);
  float sp=0.;
  for(int i=0;i<9;i++){float s=float(i);float l=fract(t*(.16+.05*h(vec2(s,2.)))+h(vec2(s,7.)));
    vec2 c=vec2((h(vec2(s,floor(t*(.16+.05*h(vec2(s,2.)))+h(vec2(s,7.)))))-.5)*.9+sin(l*9.+s)*.07,l*(.35+.65*p));
    vec2 e=(q-c)*vec2(r.x/r.y*.5,1.);sp+=smoothstep(.011,.002,length(e))*(1.-l)*smoothstep(.05,.3,p);}
  float v=clamp(f*1.15,0.,1.6);
  vec3 col=mix(vec3(.62,.09,.02),vec3(.96,.36,.05),smoothstep(.05,.45,v));
  col=mix(col,vec3(1.,.72,.2),smoothstep(.4,.85,v)); col=mix(col,vec3(1.,.95,.74),smoothstep(.85,1.35,v));
  float a=smoothstep(.02,.32,v);
  col=col*a+vec3(1.,.33,.06)*bed+vec3(1.,.7,.3)*sp; a=clamp(a+bed*.9+sp,0.,1.);
  gl_FragColor=vec4(col,a);}`;

function lightFire(canvas) {
  const gl = canvas.getContext('webgl', { alpha: true, premultipliedAlpha: true, antialias: false }), program = gl?.createProgram();
  if (!program) return null;
  for (const [type, source] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]]) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, source); gl.compileShader(shader); gl.attachShader(program, shader);
  }
  gl.bindAttribLocation(program, 0, 'a'); gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return null;
  gl.useProgram(program); gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
  const [size, clock, power] = ['r', 't', 'p'].map(n => gl.getUniformLocation(program, n));
  let want = .5, now = .5, flare = 0, gust = 0, time = 8, last = 0, frame = 0, onScreen = true;
  const draw = () => {
    gl.viewport(0, 0, canvas.width, canvas.height); gl.uniform2f(size, canvas.width, canvas.height);
    gl.uniform1f(clock, time); gl.uniform1f(power, Math.min(.92, now + flare + gust)); gl.drawArrays(gl.TRIANGLES, 0, 3);
  };
  const tick = ms => {
    frame = requestAnimationFrame(tick);
    if (ms - last < 32) return;
    const step = Math.min(.1, (ms - last) / 1000);
    last = ms; time += step * (1.15 + flare); flare *= Math.exp(-step * 1.3);
    gust = .05 * Math.sin(time * 1.9) * Math.sin(time * .47); // the wind plays with it
    if (Math.random() < step / 9) flare = Math.min(.35, flare + .16); // now and then a log gives way now += (want - now) * Math.min(1, step * 1.6);
    draw();
  };
  const go = () => {
    cancelAnimationFrame(frame);
    if (stillness.matches) { now = want; flare = gust = 0; draw(); } else if (!document.hidden && onScreen) frame = requestAnimationFrame(tick);
  };
  new IntersectionObserver(([e]) => { onScreen = e.isIntersecting; go(); }).observe(canvas);
  canvas.addEventListener('webglcontextlost', () => { cancelAnimationFrame(frame); canvas.parentElement.classList.remove('burning'); });
  document.addEventListener('visibilitychange', go); stillness.addEventListener('change', go);
  go();
  canvas.addEventListener('click', () => { if (!stillness.matches) flare = .4; }); // poke it
  return strength => { if (strength > want) flare = .3; want = strength; if (stillness.matches) go(); };
}

const canvas = document.getElementById('fire'), setFire = canvas && lightFire(canvas);
if (setFire) canvas.parentElement.classList.add('burning'); // hides the drawn flame that stands in for it

/* Puts the fire on the logs in the picture that is showing, and lets it burn as strongly as that picture says. */
function placeFire() {
  const picture = [...document.querySelectorAll('#village > svg')].find(s => s.clientWidth);
  if (!picture || !setFire) return;
  const [left, top, width, height, strength] = picture.dataset.fire.split(' ').map(Number);
  Object.assign(canvas.style, { left: left + '%', top: top + '%', width: width + '%', height: height + '%' });
  setFire(strength);
}
placeFire();
addEventListener('resize', placeFire);
document.addEventListener('village', placeFire);

/* --- sounds: made here from numbers, nothing is recorded. Off until turned on, and kept on this device --- */

const soundButton = document.getElementById('sound'), volume = document.getElementById('volume');
let on = kept('hub.sound') === 'on', loud = Number(kept('hub.volume') ?? .5), audio = null, next = 0;
if (!(loud >= 0 && loud <= 1)) loud = .5;

/* A few seconds of a small fire that can be repeated without a click. */
function fireNoise(rate, seconds) {
  let s = 7
  const rnd = () => {
    s = (Math.imul(s ^ (s >>> 15), 1 | s) + 0x6d2b79f5) | 0
    return ((s ^ (s >>> 14)) >>> 0) / 4294967296
  }
  const n = Math.floor(rate * seconds)
  const tail = Math.floor(rate * 0.5)
  const raw = new Float32Array(n + tail)
  // The low breath of the flames.
  let low = 0
  let soft = 0
  for (let i = 0; i < raw.length; i++) {
    low = low * 0.996 + (rnd() * 2 - 1) * 0.02
    soft = soft * 0.7 + (rnd() * 2 - 1) * 0.3
    raw[i] = low * 0.55 + soft * 0.012
  }
  // The end runs into the start, so the loop has no seam.
  const out = new Float32Array(n)
  for (let i = 0; i < n; i++) {
    const k = i < tail ? i / tail : 1
    out[i] = raw[i] * k + (i < tail ? raw[n + i] * (1 - k) : 0)
  }
  // Pops and snaps, now and then a few together.
  for (let at = 0.2; at < seconds - 0.2; at += 0.05 + rnd() ** 2 * 0.75) {
    const loud = 0.05 + rnd() ** 3 * 0.5
    const hz = 900 + rnd() * 2600
    const fade = 0.002 + rnd() * 0.012
    const from = Math.floor(at * rate)
    for (let i = 0; i < fade * 6 * rate && from + i < n; i++) {
      const t = i / rate
      out[from + i] += loud * Math.exp(-t / fade) * (Math.sin(2 * Math.PI * hz * t) * 0.5 + (rnd() - 0.5))
    }
  }
  return out
}

/* Wind: soft noise that swells and fades, and fits onto itself. */
function windNoise(rate, seconds) {
  const n = rate * seconds, tail = rate, raw = new Float32Array(n + tail), out = new Float32Array(n);
  let a = 0, b = 0;
  for (let i = 0; i < raw.length; i++) { a += (Math.random() * 2 - 1 - a) * .035; b += (a - b) * .06; raw[i] = b; }
  for (let i = 0; i < n; i++) {
    const k = i < tail ? i / tail : 1, swell = .55 + .3 * Math.sin(2 * Math.PI * i / n) + .15 * Math.sin(6 * Math.PI * i / n + 1);
    out[i] = (raw[i] * k + (i < tail ? raw[n + i] * (1 - k) : 0)) * swell * 3;
  }
  return out;
}

/* Crickets: short trills, far away, with pauses of different lengths. */
function cricketNoise(rate, seconds) {
  const out = new Float32Array(rate * seconds);
  for (const [hz, share, gap] of [[4100, .5, .9], [4650, .28, 1.35]]) {
    for (let at = gap / 2; at < seconds - .4; at += gap * (.75 + Math.random() * .7)) {
      for (let chirp = 0; chirp < 3; chirp++) {
        const from = Math.floor((at + chirp * .055) * rate), long = Math.floor(.035 * rate);
        for (let i = 0; i < long; i++) out[from + i] += share * Math.sin(Math.PI * i / long) ** 2 * Math.sin(2 * Math.PI * hz * i / rate);
      }
    }
  }
  return out;
}

function loop(data, rate) {
  const { ctx, master } = audio, buffer = ctx.createBuffer(1, data.length, rate), source = ctx.createBufferSource(), gain = ctx.createGain();
  buffer.copyToChannel(data, 0); source.buffer = buffer; source.loop = true; gain.gain.value = 0;
  source.connect(gain).connect(master); source.start();
  return gain.gain;
}

/* One soft note that slides from one height to another. */
function call(at, from, to, seconds, strength) {
  const { ctx, master } = audio, osc = ctx.createOscillator(), gain = ctx.createGain();
  osc.frequency.setValueAtTime(from, at); osc.frequency.exponentialRampToValueAtTime(to, at + seconds);
  gain.gain.setValueAtTime(.0001, at); gain.gain.exponentialRampToValueAtTime(strength, at + seconds * .3); gain.gain.exponentialRampToValueAtTime(.0001, at + seconds);
  osc.connect(gain).connect(master); osc.start(at); osc.stop(at + seconds);
}

/* Now and then an owl at night, or a bird by day. */
function visitor() {
  clearTimeout(next);
  if (!audio || !on || document.hidden) return;
  next = setTimeout(() => {
    const t = audio.ctx.currentTime + .05;
    if (isDark()) [[0, .28], [.42, .16], [.64, .55]].forEach(([wait, long]) => call(t + wait, 370, 335, long, .07));
    else {
      const high = 2300 + Math.random() * 1300;
      for (let i = 0, n = 2 + Math.floor(Math.random() * 4); i < n; i++) call(t + i * .15, high * (1 + Math.random() * .2), high * (.8 + Math.random() * .5), .1, .035);
    }
    visitor();
  }, (isDark() ? 25 + Math.random() * 50 : 5 + Math.random() * 12) * 1000);
}

/* Everything as loud as it should be now: crickets at night, silence in a hidden tab. */
function mood() {
  soundButton?.setAttribute('aria-pressed', on);
  soundButton?.setAttribute('aria-label', on ? 'Turn the sounds off' : 'Turn the sounds on');
  if (volume) volume.hidden = !on;
  if (!audio) return;
  const { ctx, master, fire, wind, crickets } = audio, t = ctx.currentTime, playing = on && !document.hidden;
  master.gain.setTargetAtTime(playing ? loud : 0, t, .25);
  fire.setTargetAtTime(.75, t, .5); wind.setTargetAtTime(isDark() ? .3 : .22, t, 1); crickets.setTargetAtTime(isDark() && !snowing ? .035 : 0, t, 1);
  clearTimeout(audio.rest);
  if (playing) ctx.resume().catch(() => {}); else audio.rest = setTimeout(() => ctx.suspend(), 1500); // costs nothing while silent
  visitor();
}

/* Browsers only allow sound after a click or a key. */
function wake() {
  if (on && !audio && window.AudioContext) {
    const ctx = new AudioContext(), master = ctx.createGain(), rate = 22050;
    master.gain.value = 0; master.connect(ctx.destination); audio = { ctx, master };
    Object.assign(audio, { fire: loop(fireNoise(rate, 9), rate), wind: loop(windNoise(rate, 14), rate), crickets: loop(cricketNoise(rate, 11), rate) });
  }
  mood();
}
if (soundButton) {
  volume.value = loud;
  soundButton.addEventListener('click', () => { on = !on; keep('hub.sound', on ? 'on' : 'off'); wake(); });
  volume.addEventListener('input', () => { loud = Number(volume.value); keep('hub.volume', loud); mood(); });
  const first = ev => { if (!soundButton.contains(ev.target)) wake(); removeEventListener('pointerdown', first); removeEventListener('keydown', first); };
  addEventListener('pointerdown', first); addEventListener('keydown', first);
  document.addEventListener('visibilitychange', mood);
  mood();
}

document.body.classList.toggle('snowing', snowing);
