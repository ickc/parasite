// `para serve` in browsers: the site in /site, served at the URL given (run).
const fs = require('fs');
const { webkit, chromium } = require('playwright');
const url = process.argv[2];
let failed = 0;
const ok = (c, m) => { if (!c) { failed++; console.error('FAIL', m); } else console.log('ok  ', m); };
const long = Array.from({ length: 200 }, (_, i) => `Line ${i}.\n`).join('\n');
const page = (text) => fs.writeFileSync('/site/index.md', `---\ntitle: Front\n---\n\n[]{#word}${text}\n\n${long}`);
const strip = '#para-serve-error';
(async () => {
  for (const [name, engine] of [['webkit', webkit], ['chromium', chromium]]) {
    const b = await engine.launch();
    const c = await b.newContext();
    const p = await c.newPage();
    const errors = [];
    p.on('pageerror', (e) => errors.push(String(e)));
    const says = (t) => p.waitForFunction((t) => document.body?.innerText.includes(t), t);
    // the first page of the site: there is none until now
    if (name === 'webkit') {
      await p.goto(url);
      ok((await p.textContent('body')).includes('no page at this address'), `${name}: nothing yet`);
      page('One.');
    } else {
      page('One.');
      await p.goto(url);
    }
    await says('One.');
    ok(true, `${name}: the page comes by itself`);
    await p.evaluate(() => scrollTo(0, 1500));
    page('Two.');
    await says('Two.');
    await p.waitForFunction(() => scrollY > 1000);
    ok(true, `${name}: an edit reloads it, at its place`);
    // a failed build
    fs.writeFileSync('/site/bad.md', '---\ntitle: ["<script>window.bad = 1</script><b>x</b>"\n---\n');
    await p.waitForSelector(strip);
    ok((await p.textContent(strip)).includes('bad.md'), `${name}: a failed build's message is shown`);
    ok(await p.evaluate((s) => document.querySelector(s).children.length === 0 && !window.bad, strip), `${name}: as text`);
    ok(await p.locator('text=Two.').count() === 1, `${name}: over the page as it was`);
    page('Three.');
    await says('Three.');
    await p.waitForSelector(strip);
    ok(true, `${name}: another page's edit is shown all the same`);
    fs.rmSync('/site/bad.md');
    await p.waitForSelector(strip, { state: 'detached' });
    ok(true, `${name}: and goes when a build succeeds`);
    // the config, a message with markup in it
    fs.writeFileSync('/site/parasite.toml', '"<img src=x onerror=alert(1)>" = 1\n');
    await p.waitForSelector(strip);
    ok((await p.textContent(strip)).includes('<img src=x'), `${name}: a config's error, its markup as text`);
    fs.rmSync('/site/parasite.toml');
    await p.waitForSelector(strip, { state: 'detached' });
    // tabs behind others, more than a browser has connections for a site
    // (Playwright's are all in front, so these say that they are not); one
    // brought to the front has what it missed
    let last;
    for (let i = 0; i < 8; i++) {
      last = await c.newPage();
      await last.addInitScript(() => {
        window.behind = !sessionStorage.front;
        Object.defineProperty(document, 'hidden', { get: () => window.behind });
      });
      await last.goto(url, { timeout: 10000 });
    }
    ok(true, `${name}: eight tabs more`);
    page('Four.');
    await says('Four.');
    ok((await last.textContent('body')).includes('Three.'), `${name}: a tab behind waits`);
    await last.evaluate(() => {
      sessionStorage.front = 1;
      window.behind = false;
      document.dispatchEvent(new Event('visibilitychange'));
    });
    await last.waitForFunction(() => document.body?.innerText.includes('Four.'));
    ok(true, `${name}: and reloads when it is seen`);
    // without script
    const quiet = await (await b.newContext({ javaScriptEnabled: false })).newPage();
    await quiet.goto(url);
    ok((await quiet.textContent('body')).includes('Four.'), `${name}: a page without script`);
    ok(errors.length === 0, `${name}: no script error ${errors}`);
    fs.rmSync('/site/index.md');
    await b.close();
  }
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error('FAIL', String(e)); process.exit(1); });
