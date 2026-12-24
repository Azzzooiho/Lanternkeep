// A status page for Lanternkeep, in Node.js 18 or newer. Needs no packages.
// Copy this file into your project, or use status() in your own web framework:
//   app.get('/.well-known/homelab-status.json', (req, res) => res.json(status()));   // Express
const http = require('node:http');
const { createHash, timingSafeEqual } = require('node:crypto');

const TOKEN = process.env.HOMELAB_STATUS_TOKEN || '';   // optional: empty means no token
let lastSync = Date.now();                              // your program sets this when its work succeeds

function status() {                                     // look at what you already know: no slow work here
  const late = Date.now() - lastSync > 3 * 3600e3;
  return {
    contract: 1,
    id: 'my-project',                                   // never change this
    name: 'My project',
    status: late ? 'degraded' : 'ok',                   // ok, degraded, down or unknown
    summary: late ? 'The data is getting old' : 'Everything is up to date',
    generated_at: new Date().toISOString(),
    checks: [{
      id: 'sync', label: 'Data updates', status: late ? 'degraded' : 'ok',
      message: late ? 'No update for more than 3 hours' : 'Updated on time',
      affects: 'You see old data', try: 'Check the internet connection, then restart My project',
      checked_at: new Date(lastSync).toISOString(),
    }],
    metrics: [{ id: 'memory', label: 'Memory', value: Math.round(process.memoryUsage().rss / 1e6), unit: 'MB' }],
  };
}

const hash = text => createHash('sha256').update(text).digest();
const server = http.createServer((req, res) => {
  if (req.url !== '/.well-known/homelab-status.json') return res.writeHead(404).end();
  if (TOKEN && !timingSafeEqual(hash(req.headers.authorization || ''), hash(`Bearer ${TOKEN}`))) return res.writeHead(401).end();
  res.writeHead(200, { 'Content-Type': 'application/json' }).end(JSON.stringify(status()));   // always 200
});

module.exports = { status, server };
if (require.main === module) {
  server.listen(Number(process.env.PORT || 8090), '127.0.0.1');
  setInterval(() => { lastSync = Date.now(); }, 60e3);  // your real program goes here
}
