// Offline, fictional data only. Never invoke the host share sheet or clipboard.
const { chromium, webkit } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { execFileSync } = require('node:child_process');
const root = path.resolve(process.argv[2]);
const site = path.resolve(__dirname, '../site');
const file = name => path.join(root, name);
const url = name => pathToFileURL(name).href;
const read = name => fs.readFileSync(file(name));
const privateText = /FictionOnly|你好|مرحبا|नमस्ते|café/;
fs.mkdirSync(root, { mode: 0o700 });
const python = (...args) => execFileSync('python3', args, {
  cwd: root, env: { ...process.env, T3_HOME: file('sample') }, encoding: 'utf8',
});
python(path.join(__dirname, 'fiction.py'), 'sample', '503');
const db = read('sample/userdata/statev2.sqlite');
for (const kind of ['Project', 'Message', 'Alias']) assert(db.includes('FictionOnly' + kind));
assert.doesNotMatch(python(path.join(site, 'wrapped.py'), '--year', '2026', '--timezone', 'UTC',
  '--story', path.join(site, 'index.html'), '--zip', '--words'), privateText);
python('-c', `import zipfile
with zipfile.ZipFile('threadprint.zip') as z:
    assert z.namelist() == ['threadprint.html'] and not z.testzip() and not z.comment
    item = z.infolist()[0]
    assert not item.extra and not item.comment and item.date_time == (1980,1,1,0,0,0)
    z.extractall('received')`);
const html = read('received/threadprint.html');
assert(html.equals(read('threadprint.html')));
for (const asset of [html, read('threadprint.zip'), read('threadprint.json')]) {
  assert.doesNotMatch(asset.toString(), privateText);
}
assert(html.includes(read('threadprint.json')));
assert.equal(JSON.parse(read('threadprint.json')).counts.prompts, 503);
const late = html.indexOf(read('threadprint.json')) + read('threadprint.json').length + 500;
python('-c', `import pathlib, zipfile
with zipfile.ZipFile('threadprint.zip') as z:
    for cut in (9000, ${late}):
        with z.open('threadprint.html') as source:
            pathlib.Path(f'{cut}.html').write_bytes(source.read(cut))`);
assert(read(`${late}.html`).includes(read('threadprint.json')) && late < html.length);

function checkImage(image, expected, name) {
  assert.equal(image.toString('base64') === expected, true, `${name} differs from preview`);
  assert.doesNotMatch(image.toString(), /FictionOnly/);
  let offset = 8;
  const chunks = new Set();
  while (offset < image.length) {
    const type = image.toString('ascii', offset + 4, offset + 8);
    assert(!['tEXt', 'zTXt', 'iTXt', 'eXIf'].includes(type), `${name}: ${type}`);
    chunks.add(type);
    offset += image.readUInt32BE(offset) + 12;
    if (type === 'IEND') break;
  }
  assert(chunks.has('IEND') && offset === image.length);
  fs.writeFileSync(file(name), image);
  console.log(name, [...chunks].join(','));
}

async function exercise(engine) {
  const browser = await engine.launch();
  const name = engine.name();
  try {
    const page = await browser.newPage({ offline: true, isMobile: true, hasTouch: true,
      viewport: { width: 320, height: 568 }, reducedMotion: 'reduce' });
    page.setDefaultTimeout(8000);
    const errors = [], downloads = [];
    page.on('pageerror', e => errors.push(e.message));
    page.on('request', r => { if (/^https?:/.test(r.url())) errors.push('network'); });
    page.on('download', d => downloads.push(d.suggestedFilename()));
    await page.addInitScript(() => {
      window.calls = [];
      window.mode = 'cancel';
      window.painted = [];
      const fill = CanvasRenderingContext2D.prototype.fillText;
      CanvasRenderingContext2D.prototype.fillText = function (text, ...args) {
        if (['poster', 'tp-studio-canvas'].includes(this.canvas.id)) painted.push(String(text));
        return fill.call(this, text, ...args);
      };
      const bytes = async blob => new Promise(resolve => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result.split(',')[1]);
        reader.readAsDataURL(blob);
      });
      Object.defineProperties(navigator, {
        canShare: { value: () => mode !== 'unsupported' },
        share: { configurable: true, value: async payload => {
          const f = payload.files[0];
          calls.push([Object.keys(payload), payload.files.length, f.name, f.type, f.lastModified]);
          window.shared = await bytes(f);
          if (mode === 'cancel') throw new DOMException('Canceled', 'AbortError');
          if (mode === 'denied') throw new DOMException('Denied', 'NotAllowedError');
        } },
        clipboard: { value: { write: async ([item]) => {
          window.copied = await bytes(await item.getType('image/png'));
        } } },
      });
    });
    const tap = id => page.tap('#' + id);
    const poster = () => page.locator('#poster').evaluate(c => c.toDataURL().split(',')[1]);
    const shot = key => page.screenshot({ path: file(`${name}-${key}.png`) });
    for (const cut of [9000, late]) {
      await page.goto(url(file(`${cut}.html`)));
      assert.match(await page.innerText('body'), /partial files private.*Import JSON/s);
      assert.doesNotMatch(await page.innerText('body'), /503|FictionOnly|keep going/i);
      assert(await page.isHidden('#playPrivate'));
    }
    await shot('partial');
    await page.goto(url(path.join(site, 'index.html')));
    await tap('open');
    await page.setInputFiles('#file', file('threadprint.json'));
    await tap('playPrivate');
    assert(await page.isVisible('#story'));
    await page.goto(url(file('received/threadprint.html')));
    await page.reload();
    assert(await page.isVisible('#ready') && await page.isHidden('#story'));
    assert.doesNotMatch(await page.innerText('#ready'), /503|FictionOnly|keep going/i);
    await tap('playPrivate');
    assert.doesNotMatch(await page.innerText('body'), privateText);
    await tap('inspect');
    const cover = await poster();
    const paint = () => page.evaluate(() => painted.splice(0).join(' '));
    assert.doesNotMatch(await paint(), /503|FictionOnly|keep going|gpt-5/i);
    await tap('shareImage');
    await page.waitForSelector('#posterNotice:not(:empty)');
    assert.match(await page.innerText('#posterNotice'), /canceled/i);
    assert(await page.isVisible('#preview'));
    await shot('cancel');
    const payload = [['files'], 1, 'threadprint.png', 'image/png', 0];
    assert.deepEqual(await page.evaluate(() => calls), [payload]);
    checkImage(Buffer.from(await page.evaluate(() => shared), 'base64'), cover, `${name}-cover.png`);
    await tap('copy');
    await page.waitForFunction(() => window.copied);
    checkImage(Buffer.from(await page.evaluate(() => copied), 'base64'), cover, `${name}-copy.png`);
    await tap('showFacts');
    const details = await poster();
    assert(details !== cover);
    assert.match(await paint(), /503/);
    await page.evaluate(() => { mode = 'capture'; });
    await tap('shareImage');
    await page.waitForSelector('#shareImage:enabled');
    assert.deepEqual(await page.evaluate(() => calls), [payload, payload]);
    checkImage(Buffer.from(await page.evaluate(() => shared), 'base64'), details, `${name}-details.png`);
    await tap('dismiss');
    await tap('inspect');
    assert((await poster()) === cover);
    for (const state of ['denied', 'unsupported']) {
      await page.evaluate(state => { mode = state; }, state);
      await tap('shareImage');
      await page.waitForSelector('#shareImage:enabled');
      assert.match(await page.innerText('#posterNotice'), /Save PNG/);
    }
    assert.equal(await page.evaluate(() => calls.length), 3);
    assert.deepEqual(downloads, []);
    await tap('dismiss');
    await page.evaluate(() => Object.defineProperty(navigator, 'share', { value: undefined }));
    await tap('inspect');
    assert(await page.isHidden('#shareImage'));
    await shot('fallback');
    const [download] = await Promise.all([page.waitForEvent('download'), tap('downloadPreview')]);
    assert.match(download.suggestedFilename(), /^threadprint-2026-cover-\d+x\d+\.png$/);
    const saved = `${name}-fallback.png`;
    checkImage(fs.readFileSync(await download.path()), cover, saved);
    const recipient = await browser.newPage({ offline: true });
    await recipient.goto(url(file(saved)));
    assert(await recipient.locator('img').evaluate(img => img.complete && img.naturalWidth > 0));
    await recipient.close();
    await tap('dismiss');
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    for (const studio of ['album', 'quiz', 'persona']) {
      await page.tap(`[data-make="${studio}"]`);
      for (const side of studio === 'quiz' ? ['question', 'answer'] : [studio]) {
        if (side === 'answer') await page.check('input[value="answer"]');
        const text = await paint();
        assert.doesNotMatch(text, privateText);
        if (side === 'answer') assert.match(text, /503/);
        else assert.doesNotMatch(text, /503/);
        const [png, frame] = await Promise.all([page.waitForEvent('download'), page.evaluate(() => {
          const frame = document.querySelector('#tp-studio-canvas').toDataURL().split(',')[1];
          document.querySelector('#tp-studio-save').click();
          return frame;
        })]);
        checkImage(fs.readFileSync(await png.path()), frame, `${name}-${side}.png`);
      }
      await tap('tp-studio-close');
    }
    assert.deepEqual(errors, []);
  } finally { await browser.close(); }
}

(async () => { for (const engine of [chromium, webkit]) await exercise(engine); })()
  .catch(error => { console.error(error); process.exitCode = 1; });
