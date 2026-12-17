// Drives the real index.html in jsdom against the Apps Script stand-in and the running worker.
const { JSDOM } = require('jsdom');
const assert = require('assert');
const BASE = 'http://127.0.0.1:18080';
const KEY_FILE = process.env.KEY_FILE;

function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }
async function until(fn, ms, what) {
  const end = Date.now() + ms;
  while (Date.now() < end) { const v = await fn(); if (v) return v; await sleep(250); }
  throw new Error('Timed out waiting for ' + what);
}

(async () => {
  const html = require('fs').readFileSync(require('path').join(__dirname, '..', 'index.html'), 'utf8');
  const dom = new JSDOM(html, {
    runScripts: 'dangerously', pretendToBeVisual: true, url: 'https://ghsongsmith.example/',
    beforeParse(w) {
      // The page's API address (config.js is not loaded by jsdom) and a fetch that reaches the Apps Script stand-in.
      w.SONGSMITH_API = 'https://script.google.com/macros/s/test/exec';
      w.fetch = (u, o) => fetch(BASE + '/exec', o);
      w.URL.createObjectURL = () => 'blob:test-' + Math.random();
      w.HTMLMediaElement.prototype.play = function () { this._played = true; return Promise.resolve(); };
      w.scrollTo = () => {};
      w.confirm = () => true;
      w.alert = m => { w._alerts = (w._alerts || []).concat(m); };
    },
  });
  const w = dom.window, d = w.document, $ = id => d.getElementById(id);
  const results = [];
  const ok = m => { results.push('PASS ' + m); };

  // 1. PIN gate
  await until(() => !$('gate').classList.contains('hidden'), 3000, 'gate');
  $('pin').value = 'nope'; $('pinBtn').click();
  await until(() => /Wrong PIN/.test($('gateMsg').textContent), 3000, 'wrong pin msg');
  ok('wrong PIN is refused');
  $('pin').value = '4321'; $('pinBtn').click();
  await until(() => !$('app').classList.contains('hidden'), 3000, 'app');
  assert.strictEqual(w.localStorage.getItem('songsmith_pin'), '4321');
  ok('right PIN opens the app and is remembered');
  await until(() => /Laptop is ready|making/.test($('laptopText').textContent), 5000, 'laptop online');
  ok('laptop shows online: ' + $('laptopText').textContent);
  await until(() => /No songs yet/.test($('list').textContent), 3000, 'empty list');
  ok('empty library message');

  // 2. Validation
  $('makeBtn').click();
  await until(() => /Type a style/.test($('formMsg').textContent), 3000, 'style error');
  ok('missing style is caught: ' + $('formMsg').textContent.trim());
  $('style').value = 'Worship ballad';
  $('makeBtn').click();
  await until(() => /Add lyrics/.test($('formMsg').textContent), 3000, 'lyrics error');
  ok('missing lyrics is caught');

  // 3. A write-mode song with lyric tag buttons and 2 versions
  $('title').value = 'Faithful Every Morning';
  $('styleChips').querySelector('.chip').click();
  assert.match($('style').value, /Worship ballad, Worship ballad, piano/);
  $('style').value = 'Contemporary worship ballad, warm female vocal, piano';
  $('lyrics').value = '';
  $('lyrics').selectionStart = $('lyrics').selectionEnd = 0;
  $('tagChips').children[1].click(); // [Verse]
  $('lyrics').value += 'Every morning Your mercy is new\n';
  $('lyrics').selectionStart = $('lyrics').selectionEnd = $('lyrics').value.length;
  $('tagChips').children[3].click(); // [Chorus]
  $('lyrics').value += 'Faithful, faithful';
  assert.strictEqual($('lyrics').value, '[Verse]\nEvery morning Your mercy is new\n\n[Chorus]\nFaithful, faithful');
  ok('lyric part buttons insert tags on their own lines');
  $('versions').value = '2';
  $('language').value = 'en';
  $('duration').value = '180'; $('duration').oninput();
  assert.strictEqual($('durLabel').textContent, '3:00');
  $('moreBox').open = true; $('bpm').value = '72'; $('key').value = 'G major';
  $('makeBtn').click();
  await until(() => /is in the queue/.test($('formMsg').textContent), 3000, 'queued');
  ok('song 1 queued');

  // 4. Describe mode, instrumental, Tagalog, 1 version
  $('modeDescribe').click();
  assert.ok($('writeBox').classList.contains('hidden'));
  $('title').value = 'Salamat Panginoon';
  $('description').value = 'A joyful Tagalog praise song with acoustic guitar';
  $('instrumental').checked = true; $('instrumental').onchange();
  $('language').value = 'tl'; $('versions').value = '1';
  $('bpm').value = ''; $('key').value = '';
  $('makeBtn').click();
  await until(() => /Salamat Panginoon" is in the queue/.test($('formMsg').textContent), 3000, 'queued 2');
  ok('song 2 (describe mode) queued');

  // 5. One that will fail on the laptop, with lyrics that look like a formula
  $('modeWrite').click();
  $('instrumental').checked = false; $('instrumental').onchange();
  $('title').value = '<b>FAIL test</b>';
  $('style').value = 'FAILME rock';
  $('lyrics').value = '=SUM(A1:A2)\n- dash line';
  $('versions').value = '1';
  $('makeBtn').click();
  await until(() => /FAIL test/.test($('formMsg').textContent), 3000, 'queued 3');
  ok('song 3 queued');

  // 5b. A song whose lyric helper hangs: the worker must notice and finish it without the helper.
  $('title').value = 'Stuck helper';
  $('style').value = 'STALLME hymn';
  $('lyrics').value = '[Verse]\nAmazing grace';
  $('makeBtn').click();
  await until(() => /Stuck helper" is in the queue/.test($('formMsg').textContent), 3000, 'queued 4');
  ok('song 4 (hung lyric helper) queued');
  $('title').value = 'Small memory';
  $('style').value = 'KVFAIL choir';
  $('lyrics').value = '[Verse]\nHow great Thou art';
  $('makeBtn').click();
  await until(() => /Small memory" is in the queue/.test($('formMsg').textContent), 3000, 'queued 5');
  ok('song 5 (lyric helper out of memory) queued');
  assert.ok(!d.querySelector('#list b'), 'title HTML must be escaped');
  ok('song titles are shown as text, not HTML');

  // 6. Wait for the worker to finish everything
  await until(async () => {
    await w.eval('lastSig = ""; refresh()');
    const badges = Array.from(d.querySelectorAll('.badge')).map(b => b.textContent);
    return badges.length === 5 && !badges.some(b => /Waiting|Making/.test(b)) && badges;
  }, 240000, 'songs finished');
  const badges = Array.from(d.querySelectorAll('.song')).map(s => s.querySelector('h3').textContent);
  ok('statuses: ' + badges.join(' | '));
  assert.ok(badges.some(b => /Faithful Every Morning.*Ready/.test(b)));
  assert.ok(badges.some(b => /Salamat Panginoon.*Ready/.test(b)));
  assert.ok(badges.some(b => /FAIL test.*Failed/.test(b)));
  assert.ok(badges.some(b => /Stuck helper.*Ready/.test(b)));
  assert.ok(badges.some(b => /Small memory.*Ready/.test(b)));
  ok('a lyric helper that runs out of memory is retried without it');
  ok('a hung lyric helper is retried without it and the song is made');
  assert.match($('list').textContent, /ran out of graphics memory/);
  ok('failed song shows a plain reason');

  // 7. Play and download
  const songEl = Array.from(d.querySelectorAll('.song')).find(s => /Faithful Every Morning/.test(s.textContent));
  const playBtns = songEl.querySelectorAll('button[data-act=play]');
  assert.strictEqual(playBtns.length, 2);
  assert.match(songEl.textContent, /72 BPM · G major/);
  playBtns[0].click();
  await until(() => d.querySelector('audio'), 5000, 'audio element');
  const audio = d.querySelector('audio');
  assert.ok(audio._played, 'should start playing');
  ok('play loads version 1 from Drive and starts it');
  await w.eval('lastSig = ""; refresh()');
  await sleep(500);
  // Force a redraw: the same <audio> element must survive it.
  w.eval('renderList()');
  assert.strictEqual(d.querySelector('audio'), audio);
  ok('the player survives a list refresh (music keeps playing)');
  Array.from(d.querySelectorAll('.song')).find(s => /Faithful Every Morning/.test(s.textContent)).querySelector('button[data-act=lyrics]').click();
  assert.match($('list').textContent, /Every morning Your mercy is new/);
  ok('lyrics box shows the lyrics used');

  // Chords: shown as a chart, tapping one jumps the player there
  w.eval('STATE.songs.forEach(function (x) { if (/Faithful Every Morning/.test(x.title)) x.metas = Object.assign({}, x.metas, { chords: ["0:C,2.1:Am,4.2:F,6.3:G,8.4:C"] }); }); renderList()');
  const faithful = () => Array.from(d.querySelectorAll('.song')).find(s => /Faithful Every Morning/.test(s.textContent));
  faithful().querySelector('button[data-act=chords]').click();
  assert.deepStrictEqual(Array.from(faithful().querySelectorAll('.chord b')).map(e => e.textContent), ['C', 'Am', 'F', 'G', 'C']);
  assert.match(faithful().querySelector('.chordbox .main').textContent, /Most used/);
  faithful().querySelector('.chord[data-t="4.2"]').click();
  assert.strictEqual(d.querySelector('audio').currentTime, 4.2);
  ok('chords show as a chart and tapping one seeks the player');
  assert.ok(faithful().querySelector('button[data-act=lyrics]'), 'lyrics button still there');
  const lines = Array.from(faithful().querySelectorAll('.chart .ln'));
  assert.ok(lines.length > 2, 'lyric lines in the chart');
  assert.ok(faithful().querySelector('.chart .cl'), 'chords sit above lyric lines');
  assert.ok(/Every morning Your mercy is new/.test(faithful().querySelector('.chart').textContent), 'lyrics are in the chart');
  const placed = Array.from(faithful().querySelectorAll('.chart .cl')).map(e => e.textContent.replace(/\s+/g, ' ').trim()).join(' ');
  assert.strictEqual(placed, 'C Am F G C', 'every chord appears once, in order');
  ok('chords are placed above the lyric lines');

  // 8. Reuse fills the form
  const s2 = Array.from(d.querySelectorAll('.song')).find(s => /Salamat/.test(s.textContent));
  assert.match(s2.textContent, /AI-written|joyful Tagalog/);
  s2.querySelector('button[data-act=reuse]').click();
  assert.strictEqual($('title').value, 'Salamat Panginoon');
  assert.ok(!$('describeBox').classList.contains('hidden'));
  assert.ok($('instrumental').checked);
  ok('"Make another like this" refills the form');

  // 9. Retry and delete
  const s3 = Array.from(d.querySelectorAll('.song')).find(s => /FAIL test/.test(s.textContent));
  s3.querySelector('button[data-act=retry]').click();
  await until(async () => { await w.eval('lastSig = ""; refresh()'); return /FAIL test<\/b>(Waiting|Making|Failed)/.test(Array.from(d.querySelectorAll('.song h3')).map(h => h.textContent).join('|')); }, 5000, 'retry');
  ok('Try again puts it back in line');
  await until(async () => { await w.eval('lastSig = ""; refresh()'); return /FAIL test<\/b>Failed/.test(Array.from(d.querySelectorAll('.song h3')).map(h => h.textContent).join('|')); }, 30000, 'fails again');
  const s3b = Array.from(d.querySelectorAll('.song')).find(s => /FAIL test/.test(s.textContent));
  s3b.querySelector('button[data-act=delete]').click();
  const s1 = Array.from(d.querySelectorAll('.song')).find(s => /Faithful Every Morning/.test(s.textContent));
  s1.querySelector('button[data-act=delete]').click();
  await until(async () => { await w.eval('lastSig = ""; refresh()'); return d.querySelectorAll('.song').length === 3; }, 5000, 'deleted');
  ok('Delete removes songs from the list');

  // A laptop that has seen a newer release on GitHub says so on the page.
  const key = require('fs').readFileSync(KEY_FILE, 'utf8').trim();
  await until(async () => {
    await fetch(BASE + '/exec', { method: 'POST', body: JSON.stringify({ key, action: 'heartbeat', info: { name: 'Test laptop', engine: 'ready', version: '1.1.0', update: '9.9.9' } }) });
    await w.eval('lastSig = ""; refresh()');
    return /laptop update 9\.9\.9 is out/.test($('laptopText').textContent);
  }, 15000, 'update notice');
  ok('update notice shows: ' + $('laptopText').textContent);

  // "Check for updates" tells the laptop (through the next worker reply) to look on GitHub.
  $('updBtn').click();
  assert.match($('laptopText').textContent, /Asking the laptop/);
  await until(async () => !('CHECK_UPDATE' in (await (await fetch(BASE + '/debug')).json()).props), 15000, 'worker took the check request');
  ok('Check for updates reaches the laptop');

  console.log(results.join('\n'));
  console.log('ALL PAGE TESTS PASSED');
  process.exit(0);
})().catch(e => { console.error('FAILED:', e); process.exit(1); });
