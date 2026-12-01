// Whole frontend app code as one string (static/app.js + static/js/*.js), in
// the order static/index.html loads them (#1668).
const fs = require('fs');
const path = require('path');

const ROOT = path.join(__dirname, '..');

function appSource() {
  const html = fs.readFileSync(path.join(ROOT, 'static', 'index.html'), 'utf8');
  const srcs = [...html.matchAll(/<script\s+src="(\/static\/[^"?]+)(?:\?[^"]*)?"/g)].map(m => m[1]);
  const start = srcs.indexOf('/static/app.js');
  if (start < 0) throw new Error('/static/app.js script tag not found in static/index.html');
  let last = start;
  srcs.forEach((s, i) => { if (i > start && s.startsWith('/static/js/')) last = i; });
  return srcs.slice(start, last + 1)
    .map(s => fs.readFileSync(path.join(ROOT, s.slice(1)), 'utf8'))
    .join('');
}

module.exports = { appSource };
