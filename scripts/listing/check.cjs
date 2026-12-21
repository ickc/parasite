// The listings' script, in WebKit: each built-in theme's site in /o (run).
const http = require('http'), fs = require('fs'), path = require('path');
const { webkit } = require('playwright');
const types = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css' };
const server = http.createServer((q, r) => {
  let f = path.join('/o', decodeURIComponent(q.url.split('?')[0]));
  if (f.endsWith('/')) f += 'index.html';
  fs.readFile(f, (e, b) => e ? (r.writeHead(404), r.end()) : (r.writeHead(200, { 'content-type': types[path.extname(f)] || 'application/octet-stream' }), r.end(b)));
});
let failed = 0;
const ok = (c, m) => { if (!c) { failed++; console.error('FAIL', m); } else console.log('ok  ', m); };
(async () => {
  await new Promise(r => server.listen(0, '127.0.0.1', r));
  const base = 'http://127.0.0.1:' + server.address().port;
  const b = await webkit.launch();
  for (const theme of ['para', 'ink']) {
    const p = await (await b.newContext({ viewport: { width: 390, height: 800 } })).newPage();
    const errors = [];
    p.on('pageerror', e => errors.push(String(e)));
    const n = s => p.locator(s).count();
    const at = u => `${base}/${theme}/${u}`;
    // the front page: three posts, then a button for the years
    await p.goto(at(''), { waitUntil: 'load' });
    await p.waitForSelector('.listing-more');
    ok(await n('.listing-more') === 1, `${theme}: front page has the button`);
    await p.locator('.listing-more').scrollIntoViewIfNeeded();
    await p.waitForFunction(() => document.querySelectorAll('.listing-year').length >= 3);
    ok(await n('.listing-year') === 3, `${theme}: scrolling shows three years and stops`);
    ok(await n('.listing-more') === 1, `${theme}: and asks for the next`);
    await p.click('.listing-more');
    await p.waitForFunction(() => document.querySelectorAll('.listing-year').length >= 4);
    const hrefs = await p.$$eval('article li > a', as => as.map(a => a.href));
    ok(hrefs.length === new Set(hrefs).size, `${theme}: no post twice`);
    // the archive and its filter
    await p.goto(at('archive/'), { waitUntil: 'load' });
    await p.fill('input.listing-filter', 'apples');
    await p.waitForFunction(() => /\d+ of \d+/.test(document.querySelector('.listing-status').textContent));
    ok((await p.textContent('.listing-status')).trim() === '5 of 30', `${theme}: filter finds the five posts about apples in all years`);
    await p.fill('input.listing-filter', 'c1 t1 2023');
    await p.waitForFunction(() => /\d+ of \d+/.test(document.querySelector('.listing-status').textContent));
    ok(/^\d+ of 30$/.test((await p.textContent('.listing-status')).trim()), `${theme}: several words narrow it`);
    await p.fill('input.listing-filter', '');
    ok((await p.textContent('.listing-status')).trim() === '', `${theme}: an empty filter says nothing`);
    await p.goto(at('archive/?q=apples'), { waitUntil: 'load' });
    await p.waitForFunction(() => /5 of 30/.test(document.querySelector('.listing-status').textContent));
    ok(true, `${theme}: ?q= filters on arrival`);
    // a tag's overview
    await p.goto(at('tags/'), { waitUntil: 'load' });
    await p.fill('input.listing-filter', 'Post 2025-6');
    await p.waitForFunction(() => /of 60/.test(document.querySelector('.listing-status').textContent));
    // the post is under both its tags
    ok((await p.textContent('.listing-status')).trim() === '2 of 60', `${theme}: the tags' overview filters`);
    ok(errors.length === 0, `${theme}: no script error ${errors}`);
  }
  await b.close();
  server.close();
  process.exit(failed ? 1 : 0);
})();
