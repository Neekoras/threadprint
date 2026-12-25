// Run with Playwright on NODE_PATH. Pass a new directory for the synthetic artifacts.
const { chromium, webkit } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { execFileSync } = require('node:child_process');
const root = path.resolve(process.argv[2]);
fs.mkdirSync(root, { mode: 0o700 });
const site = path.resolve(__dirname, '../site');
const url = file => pathToFileURL(file).href;
const privateText = /FictionOnly|你好|مرحبا|नमस्ते|café/;

function generate(count, cmd) {
  const cwd = path.join(root, String(count));
  fs.mkdirSync(cwd);
  const env = { ...process.env, T3_HOME: cwd, TZ: 'UTC' };
  const python = (...args) => execFileSync('python3', args, { cwd, env, encoding: 'utf8', stdio: 'pipe' });
  python(path.join(__dirname, 'fiction.py'), cwd, String(count));
  for (const f of ['index.html', 'wrapped.py']) fs.copyFileSync(path.join(site, f), path.join(cwd, f));
  assert.match(cmd, /^python3 wrapped\.py --story index\.html --zip --year 2026( --words)?$/);
  const run = () => python(...cmd.split(' ').slice(1));
  if (!count) {
    assert.throws(run, /No T3 activity found/);
    assert(!fs.readdirSync(cwd).some(f => f.startsWith('threadprint')));
    return;
  }
  assert.doesNotMatch(run(), privateText);
  const file = path.join(cwd, 'threadprint.html');
  const html = fs.readFileSync(file, 'utf8');
  const json = fs.readFileSync(path.join(cwd, 'threadprint.json'), 'utf8');
  assert.doesNotMatch(html, privateText);
  assert(html.includes(json));
  const data = JSON.parse(json);
  assert.equal(data.counts.prompts, count);
  assert.equal(data.counts.runs, count);
  assert.equal(data.hours.reduce((a, b) => a + b), count);
  assert.equal(data.words.length > 0, cmd.includes('--words'));
  return { file, html, json };
}

(async () => {
  const browser = await chromium.launch();
  try {
    let large, small;
    for (const width of [375, 1280]) {
      const page = await browser.newPage({ offline: true, reducedMotion: 'reduce', isMobile: width < 500,
        hasTouch: width < 500, viewport: {width, height: 812} });
      page.setDefaultTimeout(5000);
      const errors = [];
      page.on('pageerror', e => errors.push(e.message));
      page.on('request', r => { if (/^https?:/.test(r.url())) errors.push('external request'); });
      const shot = label => page.screenshot({path: path.join(root, `${width}-${label}-screen.png`)});
      const click = selector => width < 500 ? page.tap(selector) : page.click(selector);
      await page.addInitScript(() => {
        window.painted = [];
        const draw = CanvasRenderingContext2D.prototype.fillText;
        CanvasRenderingContext2D.prototype.fillText = function (...args) {
          window.painted.push(String(args[0]));
          return draw.apply(this, args);
        };
        Object.defineProperty(navigator, 'clipboard', {value: {writeText: async t => window.requestCopy = t}});
      });
      await page.goto(url(path.join(site, 'index.html')));
      const lists = JSON.parse(execFileSync('python3', ['-c', `
import json, runpy, sys
w = runpy.run_path(sys.argv[1])
print(json.dumps([sorted(w['PUBLIC_MODELS']), sorted(w['VOCAB'] | {'no','thank','thanks'}), sorted(w['PHRASES'])]))
`, path.join(site, 'wrapped.py')]));
      assert.deepEqual(await page.evaluate(() => [publicModels, publicWords, publicPhrases].map(s => [...s].sort())), lists);
      await click('#begin');
      await shot('generator');
      await page.selectOption('#exportYear', '2026');
      await click('#promptCopy');
      const cmd = await page.textContent('#command');
      assert(!(cmd.includes('--words')));
      assert((await page.evaluate(() => window.requestCopy)).includes(cmd));
      assert.match(await page.evaluate(() => window.requestCopy), /threadprint\.zip, threadprint\.json and the original unmodified index\.html/);
      await click('#withWords');
      const words = await page.textContent('#command');
      assert.equal(words, cmd + ' --words');
      if (!large) {
        generate(0, cmd);
        small = generate(3, cmd);
        large = generate(50000, words);
      }
      const choose = (name, text) => page.setInputFiles('#file', {name, mimeType: 'application/json', buffer: Buffer.from(text)});
      for (const [name, message] of [['recap.zip', 'Extract'], ['partial.json', 'complete Threadprint']]) {
        await choose(name, '{');
        await page.waitForFunction(m => document.querySelector('#error').innerText.includes(m), message);
      }
      await shot('recovery');
      const sparse = {...JSON.parse(small.json), legacy: true, counts: {prompts: 1}, days: {}, hours: Array(24).fill(0)};
      await page.evaluate(() => { document.querySelector('#error').textContent = ''; });
      await choose('sparse.json', JSON.stringify(sparse));
      await page.waitForFunction(() => document.querySelector('#error').innerText.includes('complete Threadprint'));
      const custom = JSON.parse(small.json);
      const zero = {days: {}, hours: Array(24).fill(0)};
      for (const summary of [
        {...custom, legacy: true, counts: {runs: 3}},
        {...custom, ...zero, counts: {runs: 3}},
        {...custom, ...zero, legacy: true, counts: {created: 1}},
      ]) {
        await choose('valid.json', JSON.stringify(summary));
        await page.waitForSelector('#ready:visible');
        await click('#cancelPrivate');
      }
      for (const mismatch of [{hours: zero.hours}, {days: {}}, {legacy: true, counts: {runs: 4}}]) {
        await choose('damaged.json', JSON.stringify({...custom, ...mismatch}));
        await page.waitForSelector('#importer[open] #error:not(:empty)');
        assert.match(await page.innerText('#error'), /complete Threadprint/);
        await click('#close');
      }
      await page.reload();
      await click('#begin');
      custom.words = [['FictionOnlyWord', 3]];
      custom.phrases = [['FictionOnlyPhrase', 3]];
      custom.models = custom.personal = custom.delegated = [['FictionOnlyAlias', 3]];
      custom.months = [[1, 'FictionOnlyAlias']];
      await choose('partial.json', JSON.stringify(custom));
      await page.waitForSelector('#ready:visible');
      await page.keyboard.press('Escape');
      await page.waitForSelector('#reopen:focus');
      await page.keyboard.press('Enter');
      await page.waitForSelector('#playPrivate:focus');
      await page.keyboard.press('Enter');
      await page.waitForSelector('#story:visible');
      await page.waitForSelector('#next:focus');
      await page.selectOption('#length', 'all');
      assert.doesNotMatch(await page.evaluate(() => JSON.stringify(cards)), privateText);
      assert.match(await page.evaluate(() => JSON.stringify(cards)), /Custom model/);
      const broken = path.join(root, `broken-${width}.html`);
      const inconsistent = {...JSON.parse(small.json), hours: zero.hours};
      fs.writeFileSync(broken, small.html.replace(small.json, JSON.stringify(inconsistent)));
      await page.goto(url(broken));
      assert.match(await page.innerText('#error'), /incomplete/);
      assert(await page.isHidden('#ready'));
      fs.writeFileSync(broken, small.html.replace(small.json, '{'));
      await page.goto(url(broken));
      assert.match(await page.innerText('#error'), /incomplete/);
      assert(await page.isVisible('#drop'));
      if (width === 375) {
        const phone = await webkit.launch();
        try {
          const tab = await phone.newPage({ offline: true, isMobile: true, hasTouch: true,
            viewport: { width: 320, height: 568 } });
          tab.on('pageerror', e => errors.push(e.message));
          tab.on('request', r => { if (/^https?:/.test(r.url())) errors.push('external request'); });
          await tab.goto(url(broken));
          await tab.screenshot({ path: path.join(root, '320-recovery-webkit.png') });
          async function fullyVisible(id) {
            const visible = await tab.locator(id).evaluate(el => new Promise(resolve => {
              const observer = new IntersectionObserver(([entry]) => {
                observer.disconnect();
                resolve(entry.intersectionRatio);
              });
              observer.observe(el);
            }));
            assert(visible > 0.99, `${id} clipped on first open: ${visible}`);
          }
          tab.setDefaultTimeout(5000);
          await fullyVisible('#error');
          await fullyVisible('#drop');
          await tab.setInputFiles('#file', path.join(path.dirname(small.file), 'threadprint.json'));
          await tab.tap('#cancelPrivate');
          await tab.waitForSelector('#reopen:focus');
          await tab.tap('#reopen');
          assert(await tab.isHidden('#story'));
          await tab.tap('#playPrivate');
          await tab.tap('#inspect');
          await fullyVisible('#downloadPreview');
          await tab.tap('#dismiss');
          await tab.tap('#finish');
          await tab.tap('#reopen');
          assert(await tab.isVisible('#ready') && await tab.isHidden('#story'));
          await tab.tap('#cancelPrivate');
          await Promise.all([tab.waitForEvent('load'), tab.tap('#forgetImport')]);
          assert(await tab.isHidden('#reopen') && await tab.isHidden('#forgetImport'));
          await tab.tap('#close');
          await tab.tap('#begin');
          await fullyVisible('#promptCopy');
        } finally { await phone.close(); }
      }
      fs.writeFileSync(broken, small.html.replace(/<button [^>]*id="playPrivate"[^>]*>.*?<\/button>/, ''));
      await page.reload();
      assert.match(await page.innerText('#error'), /clean copy of Threadprint/);
      assert(await page.isHidden('#drop') && await page.isHidden('#open') && await page.isDisabled('#file'));
      await page.evaluate(json => {
        const dataTransfer = new DataTransfer();
        dataTransfer.items.add(new File([json], 'threadprint.json'));
        window.dispatchEvent(new DragEvent('drop', {dataTransfer}));
      }, small.json);
      assert.match(await page.innerText('#error'), /player is damaged.*index\.html/);
      const backup = path.join(root, `backup-${width}`);
      fs.mkdirSync(backup);
      const source = path.dirname(small.file);
      // Use same-origin Blob links: Chromium may navigate to sibling file: HTML instead of downloading it.
      await page.goto('about:blank');
      for (const name of ['index.html', 'threadprint.json']) {
        const bytes = fs.readFileSync(path.join(source, name));
        await page.evaluate(([name, text]) => {
          const link = document.createElement('a');
          link.download = link.textContent = name;
          link.href = URL.createObjectURL(new Blob([text], {type: 'application/octet-stream'}));
          document.body.replaceChildren(link);
        }, [name, bytes.toString('utf8')]);
        const [download] = await Promise.all([page.waitForEvent('download'), click('a')]);
        assert.equal(download.suggestedFilename(), name);
        await download.saveAs(path.join(backup, name));
        assert(fs.readFileSync(path.join(backup, name)).equals(bytes));
      }
      await page.goto(url(path.join(backup, 'index.html')));
      const [picker] = await Promise.all([page.waitForEvent('filechooser'), click('#open')]);
      await picker.setFiles(path.join(backup, 'threadprint.json'));
      await click('#playPrivate');
      await page.waitForSelector('#story:visible');
      // Simulate the file viewer's download locally, without a server or an account.
      const folder = path.dirname(large.file);
      const handoff = path.join(folder, `download-${width}.html`);
      fs.writeFileSync(handoff, '<a href="threadprint.zip" download>Download ZIP</a>');
      await page.goto(url(handoff));
      const [archive] = await Promise.all([page.waitForEvent('download'), click('a')]);
      assert.equal(archive.suggestedFilename(), 'threadprint.zip');
      const received = path.join(root, `received-${width}`);
      const zip = path.join(received, archive.suggestedFilename());
      await archive.saveAs(zip);
      assert(fs.readFileSync(zip).equals(fs.readFileSync(path.join(folder, 'threadprint.zip'))));
      execFileSync('python3', ['-m', 'zipfile', '-e', zip, received]);
      assert.deepEqual(fs.readdirSync(received).sort(), ['threadprint.html', 'threadprint.zip']);
      await page.goto(url(path.join(received, 'threadprint.html')));
      await page.waitForSelector('#ready:visible');
      assert.doesNotMatch(await page.innerText('#ready'), /50,000|please|keep going|gpt-5/i);
      await shot('ready');
      await click('#cancelPrivate');
      await click('#reopen');
      await click('#playPrivate');
      await click('#next');
      assert.equal(await page.textContent('#index'), '02');
      await page.selectOption('#length', 'all');
      const track = await page.locator('#jump option').evaluateAll(opts => opts.findIndex(o => o.text.includes('On repeat')));
      assert(track >= 0);
      await page.selectOption('#jump', {index:track});
      await page.evaluate(() => { window.painted = []; });
      await click('#inspect');
      await shot('cover');
      assert.equal(await page.evaluate(() => getComputedStyle(document.querySelector('#preview'), '::backdrop').backgroundColor), 'rgb(16, 17, 22)');
      assert(await page.evaluate(() => document.querySelector('#preview').scrollWidth <= document.querySelector('#preview').clientWidth));
      assert.doesNotMatch(await page.evaluate(() => window.painted.join(' ')), /please|keep going|50,000|gpt-5/i);
      for (const mode of ['cover', 'details']) {
        if (mode === 'details') {
          await click('#showFacts');
          assert.match(await page.evaluate(() => window.painted.join(' ')), /keep going/i);
        }
        const preview = await page.evaluate(() => document.querySelector('#poster').toDataURL().split(',')[1]);
        const [download] = await Promise.all([page.waitForEvent('download'), click('#downloadPreview')]);
        assert.equal(fs.readFileSync(await download.path()).toString('base64'), preview);
        await download.saveAs(path.join(root, `${width}-${mode}.png`));
      }
      await click('#dismiss');
      await click('#inspect');
      assert.equal(await page.isChecked('#showFacts'), false);
      assert.doesNotMatch(await page.evaluate(() => window.painted.join(' ')), privateText);
      await click('#dismiss');
      for (const mode of ['album', 'quiz', 'persona', 'video']) {
        await page.evaluate(() => { window.painted = []; });
        await click(`[data-make="${mode}"]`);
        assert.equal(await page.evaluate(() => getComputedStyle(document.querySelector('dialog[open]'), '::backdrop').backgroundColor), 'rgb(16, 17, 22)');
        if (mode === 'video') {
          assert.equal(await page.isChecked('#tpVideoActivity'), false);
          assert.equal(await page.isChecked('#tpVideoHighlights'), false);
          if (width === 1280 && process.env.RECORD_VIDEO) {
            await click('#tpVideoRecord');
            await page.waitForSelector('#tpVideoDownload:visible', {timeout: 35000});
            const [movie] = await Promise.all([page.waitForEvent('download'), click('#tpVideoDownload')]);
            await movie.saveAs(path.join(root, movie.suggestedFilename()));
          }
          await click('#tpVideoClose');
        } else {
          const [download] = await Promise.all([page.waitForEvent('download'), click('#tp-studio-save')]);
          assert(fs.statSync(await download.path()).size > 1000);
          await click('#tp-studio-close');
        }
        const painted = await page.evaluate(() => window.painted.join(' '));
        assert.doesNotMatch(painted, privateText);
        assert.doesNotMatch(painted, /please|keep going|50,000|gpt-5/i, mode);
      }
      await click('#finish');
      await click('#reopen');
      await page.keyboard.press('Enter');
      await page.waitForSelector('#story:visible');
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width, 'offline ZIP playback, recovery, private preview and PNG bytes passed');
    }
  } finally { await browser.close(); }
})();
