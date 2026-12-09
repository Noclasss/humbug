// Runs the page's #test self-check in Node: node tools/selfcheck.js. Exit code 1 on failure.
const html = require('fs').readFileSync(require('path').join(__dirname, '..', 'index.html'), 'utf8');
if (/[^\x00-\x7f]/.test(html)) { console.error('index.html must stay ASCII-only'); process.exit(1); }
const ls = {}; let out = '';
global.location = { hash: '#test', origin: '', pathname: '' };
global.localStorage = { getItem: k => ls[k] ?? null, setItem: (k, v) => ls[k] = String(v) };
global.Image = class { set src(u) { setTimeout(() => this.onload(), 0); } };
global.document = { getElementById: () => ({ set innerHTML(v) { out = v; }, focus() {} }) };
global.alert = m => { console.log(m); if (!/passed/.test(m)) process.exit(1); };
new Function(html.match(/<script>([\s\S]*)<\/script>/)[1])();
