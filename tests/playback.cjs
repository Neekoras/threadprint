// Exercise a real extracted, fictional recap. No user database or network.
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium, webkit } = require('playwright');

const root = path.resolve(__dirname, '..');
const cwd = path.resolve(process.argv[2]);
fs.mkdirSync(cwd, { mode: 0o700 });
function python(...args) {
  execFileSync('python3', ['-B', ...args], { cwd, env: { ...process.env, T3_HOME: cwd } });
}
python(path.join(root, 'tests/fiction.py'), cwd, '50000');
python(path.join(root, 'site/wrapped.py'), '--db', 'userdata/statev2.sqlite', '--year', '2026',
  '--timezone', 'UTC', '--words', '--story', path.join(root, 'site/index.html'), '--zip');
python('-m', 'zipfile', '-e', 'threadprint.zip', 'received');
const url = pathToFileURL(path.join(cwd, 'received/threadprint.html')).href;
const portrait = { width: 320, height: 568 };

async function check(engine) {
  const browser = await engine.launch();
  try {
    const errors = [];
    const page = await browser.newPage({ offline: true, hasTouch: true, isMobile: true,
      viewport: portrait, reducedMotion: 'reduce' });
    page.setDefaultTimeout(6000);
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', r => { if (/^https?:/.test(r.url())) errors.push(r.url()); });
    const tap = s => page.tap(s);
    const shot = name => page.screenshot({ path: path.join(cwd, `${engine.name()}-${name}.png`) });
    const selected = () => page.locator('#jump').evaluate(e => e.selectedIndex);
    await page.goto(url);
    await tap('#playPrivate');
    const next = await page.locator('#next').boundingBox();
    assert(next.y + next.height <= portrait.height, JSON.stringify(next));
    assert.match(await page.innerText('#headline'), /50,000/);
    const count = await page.locator('#jump option').count();
    for (let i = 1; i <= count; i++) {
      await tap('#next');
      assert.equal(await selected(), i % count);
      const box = await page.locator('#headline').boundingBox();
      assert(box.y >= 0 && box.y + box.height <= portrait.height, `${i}: ${JSON.stringify(box)}`);
      if (i === 1 || i === count) await shot(`next-${i}`);
    }
    if (engine === chromium) {
      const cdp = await page.context().newCDPSession(page);
      const { y } = await page.locator('#headline').boundingBox();
      for (const [type, x] of [['touchStart', 250], ['touchMove', 140], ['touchMove', 60], ['touchEnd']]) {
        await cdp.send('Input.dispatchTouchEvent', { type, touchPoints: x ? [{ x, y: y + 12 }] : [] });
      }
      await page.waitForFunction(() => document.querySelector('#jump').selectedIndex === 1);
    }
    await page.setViewportSize({ width: 1100, height: 768 });
    await page.selectOption('#length', 'all');
    const all = await page.locator('#jump option').count();
    await page.selectOption('#jump', String(all - 1));
    await page.focus('#list [aria-current]');
    await page.keyboard.press('ArrowLeft');
    assert.equal(await selected(), all - 2);
    assert(await page.isVisible('#list [aria-current]:focus'));
    await page.selectOption('#jump', '0');
    // Translation stress fixture only: never import arbitrary captions via private JSON.
    await page.addStyleTag({ content: '#storyText * { font-family: MissingTestFace, serif !important }' });
    const caption = '夏の物語と家族の思い出'.repeat(8) + ' مرحبا नमस्ते café 👩🏽‍💻';
    const lines = await page.evaluate(text => {
      cards[0].bio = ['Test', text];
      show(0);
      const ctx = document.createElement('canvas').getContext('2d');
      const lines = [];
      ctx.fillText = (line, x, y) => lines.push({ line, y, width: ctx.measureText(line).width });
      blockText(ctx, text, 560, 135, 48, 'white');
      return lines;
    }, caption);
    assert(lines.every(l => l.width <= 930 && l.y <= 695), JSON.stringify(lines));
    assert.equal(lines.map(l => l.line).join('').replaceAll(' ', ''), caption.replaceAll(' ', ''));
    for (const size of [{ width: 568, height: 320 }, portrait]) {
      await page.setViewportSize(size);
      assert.equal(await page.innerText('#reaction'), caption);
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    }
    await page.locator('#reaction').scrollIntoViewIfNeeded();
    await shot('caption');
    await tap('[data-make=video]');
    assert.equal(await page.innerText('#tpVideoPlay'), 'Play preview');
    await tap('#tpVideoActivity');
    await page.selectOption('#tpVideoScene', '1');
    await tap('#tpVideoPlay');
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    assert.equal(await page.innerText('#tpVideoPlay'), 'Pause preview');
    const leaveAndReturn = () => page.evaluate(() => {
      Object.defineProperty(document, 'hidden', { configurable: true, value: true });
      document.dispatchEvent(new Event('visibilitychange'));
      delete document.hidden;
      document.dispatchEvent(new Event('visibilitychange'));
    });
    await leaveAndReturn();
    assert.equal(await page.innerText('#tpVideoPlay'), 'Resume preview');
    await tap('#tpVideoPlay');
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    assert.equal(await page.inputValue('#tpVideoScene'), '1');
    assert.match(await page.innerText('#tpVideoFrame'), /Runs: 50,000/);
    await page.evaluate(() => {
      const media = matchMedia('(prefers-reduced-motion: reduce)');
      media.addEventListener('change', event => { window.motionEnabled = !event.matches; });
    });
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    await page.waitForFunction(() => window.motionEnabled);
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.waitForFunction(() => document.querySelector('#tpVideoPlay').textContent === 'Resume preview');
    if (engine === chromium && process.env.RECORD_VIDEO === '1') {
      await tap('#tpVideoClose');
      await page.evaluate(() => {
        const supports = MediaRecorder.isTypeSupported.bind(MediaRecorder);
        MediaRecorder.isTypeSupported = type => type.startsWith('video/webm') && supports(type);
      });
      await tap('[data-make=video]');
      await tap('#tpVideoRecord');
      await leaveAndReturn();
      assert.match(await page.innerText('#tpVideoStatus'), /Record again/);
      assert(await page.isHidden('#tpVideoDownload'));
      assert(await page.evaluate(() => document.querySelector('#tpVideoStatus').getBoundingClientRect().bottom <=
        document.querySelector('#tpVideo').getBoundingClientRect().bottom));
      await shot('interrupted');
      await tap('#tpVideoRecord');
      await page.waitForSelector('#tpVideoDownload:visible', { timeout: 15000 });
      const [movie] = await Promise.all([page.waitForEvent('download'), tap('#tpVideoDownload')]);
      assert.match(movie.suggestedFilename(), /\.webm$/);
      await movie.saveAs(path.join(cwd, 'retry.webm'));
    }
    await tap('#tpVideoClose');
    await tap('#finish');
    await page.waitForSelector('#reopen');
    await page.addInitScript(() => {
      const mode = location.hash.slice(1);
      if (mode === 'noCanvas') HTMLCanvasElement.prototype.getContext = () => null;
      if (mode === 'noRecorder') delete window.MediaRecorder;
      if (mode === 'noCodec') window.MediaRecorder = class { static isTypeSupported() { throw Error('off'); } };
    });
    for (const mode of ['noRecorder', 'noCanvas', 'noCodec']) {
      await page.goto('about:blank');
      await page.goto(`${url}#${mode}`);
      await tap('#playPrivate');
      await tap('[data-make=video]');
      assert(await page.isVisible('#tpVideoFallback'));
      assert(await page.isHidden('#tpVideoRecord'));
      assert(await page.locator('#tpVideo').evaluate(d => d.scrollWidth <= d.clientWidth));
      await shot(mode);
      await tap('#tpVideoClose');
      if (mode === 'noCanvas') {
        await tap('#inspect');
        assert.match(await page.innerText('#notice'), /Images are unavailable/);
        await tap('#next');
        assert.equal(await selected(), 1);
      }
    }
    assert.deepEqual(errors, []);
    console.log(engine.name(), { count, all, lines: lines.length, errors });
  } finally {
    await browser.close();
  }
}
(async () => { for (const engine of [chromium, webkit]) await check(engine); })()
  .catch(error => { console.error(error); process.exitCode = 1; });
