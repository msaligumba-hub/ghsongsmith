/**
 * GH Songsmith — Apps Script backend
 *
 * This script is the API behind the GH Songsmith website (index.html on
 * GitHub Pages), exactly like GH Scribe. It does three things:
 *   1. Checks the site PIN and answers the web page (POST JSON with a "pin").
 *   2. Keeps the list of songs in a Google Sheet (the queue).
 *   3. Lets the laptop worker pick up songs (POST JSON with the worker "key"),
 *      and saves the finished MP3 files into a private Google Drive folder.
 *
 * The songs themselves are made on your laptop by ACE-Step. Nothing
 * here costs money and nothing is sent to an outside AI service.
 *
 * FIRST TIME:
 *   1. Change SITE_PIN below to your own PIN.
 *   2. Pick "setup" in the function menu at the top and press Run.
 *   3. Open View > Logs (or Execution log) and copy the worker key
 *      into songsmith.ini on your laptop.
 */

// The PIN people type to use the site. Change this before you deploy.
const SITE_PIN = 'change-me';

// If the laptop hasn't checked in for this many seconds, the page shows it as offline.
const ONLINE_SECONDS = 90;

// A song that has been "making" for longer than this is handed out again
// (for example if the laptop was turned off in the middle of a song).
const STALE_MINUTES = 25;

const SHEET_NAME = 'Songs';
const COLUMNS = [
  'id', 'created', 'title', 'mode', 'style', 'lyrics', 'description',
  'instrumental', 'language', 'duration', 'versions', 'bpm', 'key',
  'status', 'progress', 'started', 'finished', 'error', 'fileIds',
  'captionUsed', 'lyricsUsed', 'metas', 'updated'
];

const MAX_TITLE = 120;
const MAX_STYLE = 600;
const MAX_LYRICS = 6000;
const MAX_DESCRIPTION = 600;
const LANGUAGES = ['auto', 'en', 'tl', 'es', 'id', 'ms', 'ja', 'ko', 'zh', 'pt', 'fr', 'de', 'hi', 'vi', 'th'];

// ---------------------------------------------------------------------------
// One-time setup
// ---------------------------------------------------------------------------

/** Run this once from the Apps Script editor. */
function setup() {
  const props = PropertiesService.getScriptProperties();

  let sheetId = props.getProperty('SHEET_ID');
  if (!sheetId) {
    const ss = SpreadsheetApp.create('GH Songsmith Database');
    sheetId = ss.getId();
    props.setProperty('SHEET_ID', sheetId);
  }
  const ss = SpreadsheetApp.openById(sheetId);
  let sheet = ss.getSheetByName(SHEET_NAME);
  if (!sheet) {
    sheet = ss.getSheets()[0];
    sheet.setName(SHEET_NAME);
  }
  sheet.getRange(1, 1, 1, COLUMNS.length).setValues([COLUMNS]);
  sheet.setFrozenRows(1);

  let folderId = props.getProperty('FOLDER_ID');
  if (!folderId) {
    folderId = DriveApp.createFolder('GH Songsmith Songs').getId();
    props.setProperty('FOLDER_ID', folderId);
  }

  let key = props.getProperty('WORKER_KEY');
  if (!key) {
    key = Utilities.getUuid().replace(/-/g, '') + Utilities.getUuid().replace(/-/g, '');
    props.setProperty('WORKER_KEY', key);
  }

  if (SITE_PIN === 'change-me') {
    Logger.log('WARNING: you have not changed SITE_PIN yet. Change it at the top of Code.gs.');
  }
  Logger.log('Setup done.');
  Logger.log('Sheet: ' + ss.getUrl());
  Logger.log('Songs folder: ' + DriveApp.getFolderById(folderId).getUrl());
  Logger.log('Worker key (copy this into songsmith.ini on your laptop): ' + key);
  return key;
}

/** Run this if you ever want a new worker key (the old one stops working). */
function makeNewWorkerKey() {
  PropertiesService.getScriptProperties().deleteProperty('WORKER_KEY');
  return setup();
}

// ---------------------------------------------------------------------------
// Web page API (the page POSTs text/plain JSON, so the browser sends no CORS preflight)
// ---------------------------------------------------------------------------

function doGet() {
  return json_({ ok: true, app: 'GH Songsmith API' });
}

function checkPin_(pin) {
  if (SITE_PIN === 'change-me') throw new Error('The site PIN has not been set yet. Change SITE_PIN in Code.gs.');
  if (String(pin || '') !== String(SITE_PIN)) throw new Error('Wrong PIN.');
}

/** Called by the page to check a PIN. */
function apiLogin(pin) {
  checkPin_(pin);
  return { ok: true };
}

/** Called by the page: laptop status and the song list. */
function apiState(pin) {
  checkPin_(pin);
  const songs = readSongs_()
    .filter(function (s) { return s.status !== 'deleted'; })
    .map(publicSong_)
    .reverse();
  return { laptop: laptopStatus_(), songs: songs };
}

/** Called by the page to add a song to the queue. */
function apiCreate(pin, form) {
  checkPin_(pin);
  const job = cleanForm_(form || {});
  const lock = LockService.getScriptLock();
  lock.waitLock(30000);
  try {
    const sheet = getSheet_();
    const now = new Date().toISOString();
    const song = Object.assign(job, {
      id: Utilities.getUuid(),
      created: now,
      status: 'waiting',
      progress: '',
      started: '',
      finished: '',
      error: '',
      fileIds: '',
      captionUsed: '',
      lyricsUsed: '',
      metas: '',
      updated: now
    });
    sheet.appendRow(COLUMNS.map(function (c) { return toCell_(song[c]); }));
    return publicSong_(song);
  } finally {
    lock.releaseLock();
  }
}

/** Called by the page: remove a song from the list and move its files to the Drive trash. */
function apiDelete(pin, id) {
  checkPin_(pin);
  updateSong_(id, function (song) {
    if (song.status === 'making') throw new Error('This song is being made right now. Delete it once it is done.');
    String(song.fileIds || '').split(',').filter(String).forEach(function (fid) {
      try { DriveApp.getFileById(fid).setTrashed(true); } catch (e) { /* already gone */ }
    });
    song.status = 'deleted';
    return song;
  });
  return { ok: true };
}

/** Called by the page: put a failed or stopped song back in the queue. */
function apiRetry(pin, id) {
  checkPin_(pin);
  return publicSong_(updateSong_(id, function (song) {
    if (song.status !== 'failed') throw new Error('Only a song that failed can be tried again.');
    song.status = 'waiting';
    song.error = '';
    song.progress = '';
    song.started = '';
    return song;
  }));
}

/** Called by the page: ask the laptop to look for a new version right now (it hears about it within seconds). */
function apiCheckUpdate(pin) {
  checkPin_(pin);
  PropertiesService.getScriptProperties().setProperty('CHECK_UPDATE', '1');
  return { ok: true };
}

/** Called by the page: the MP3 of one version, as base64, so it can play without sharing the file. */
function apiAudio(pin, id, index) {
  checkPin_(pin);
  const song = findSong_(id);
  if (!song) throw new Error('Song not found.');
  const ids = String(song.fileIds || '').split(',').filter(String);
  const fid = ids[Number(index) || 0];
  if (!fid) throw new Error('That version is not ready.');
  const file = DriveApp.getFileById(fid);
  const blob = file.getBlob();
  return { name: file.getName(), mime: blob.getContentType() || 'audio/mpeg', b64: Utilities.base64Encode(blob.getBytes()) };
}

// ---------------------------------------------------------------------------
// Laptop worker API (POST JSON with the worker key)
// ---------------------------------------------------------------------------

function doPost(e) {
  let body;
  try {
    body = JSON.parse((e && e.postData && e.postData.contents) || '{}');
  } catch (err) {
    return json_({ ok: false, error: 'Bad JSON' });
  }
  try {
    if (body.key !== undefined) {
      const key = PropertiesService.getScriptProperties().getProperty('WORKER_KEY');
      if (!key || body.key !== key) return json_({ ok: false, error: 'Wrong worker key' });
      return json_(Object.assign({ ok: true }, workerAction_(body)));
    }
    return json_({ ok: true, result: pageAction_(body) });
  } catch (err) {
    return json_({ ok: false, error: String(err && err.message || err) });
  }
}

/** What the web page may ask for. Every one checks the PIN. */
function pageAction_(body) {
  const a = body.args || [];
  switch (body.action) {
    case 'login': return apiLogin(body.pin);
    case 'state': return apiState(body.pin);
    case 'create': return apiCreate(body.pin, a[0]);
    case 'delete': return apiDelete(body.pin, a[0]);
    case 'retry': return apiRetry(body.pin, a[0]);
    case 'audio': return apiAudio(body.pin, a[0], a[1]);
    case 'checkupdate': return apiCheckUpdate(body.pin);
    default: throw new Error('Unknown action');
  }
}

function workerAction_(body) {
  switch (body.action) {
    case 'heartbeat':
      saveHeartbeat_(body.info);
      return { checkUpdate: takeCheckUpdate_() };
    case 'next':
      saveHeartbeat_(body.info);
      return { job: claimNext_(), checkUpdate: takeCheckUpdate_() };
    case 'progress':
      updateSong_(body.id, function (song) {
        if (song.status !== 'making') return song;
        song.progress = String(body.text || '').slice(0, 200);
        return song;
      });
      saveHeartbeat_(body.info);
      return {};
    case 'upload':
      return { fileId: saveUpload_(body) };
    case 'complete':
      updateSong_(body.id, function (song) {
        song.status = 'ready';
        song.finished = new Date().toISOString();
        song.progress = '';
        song.error = '';
        song.fileIds = (body.fileIds || []).join(',');
        song.captionUsed = String(body.caption || '').slice(0, 2000);
        song.lyricsUsed = String(body.lyrics || '').slice(0, MAX_LYRICS);
        song.metas = JSON.stringify(body.metas || {});
        return song;
      });
      return {};
    case 'fail':
      updateSong_(body.id, function (song) {
        song.status = 'failed';
        song.finished = new Date().toISOString();
        song.progress = '';
        song.error = String(body.error || 'Unknown error').slice(0, 500);
        return song;
      });
      return {};
    case 'release':
      // The worker is shutting down in the middle of a song: put it back in the queue.
      updateSong_(body.id, function (song) {
        if (song.status === 'making') { song.status = 'waiting'; song.started = ''; song.progress = ''; }
        return song;
      });
      return {};
    default:
      throw new Error('Unknown action');
  }
}

/** The row number of the next song to make (a waiting one, or one stuck in "making"), or 0. Reads only 3 columns. */
function nextRow_(sheet) {
  const last = sheet.getLastRow();
  if (last < 2) return 0;
  const first = COLUMNS.indexOf('status') + 1;
  const width = COLUMNS.indexOf('updated') - COLUMNS.indexOf('status') + 1;
  const block = sheet.getRange(2, first, last - 1, width).getValues();
  const iStarted = COLUMNS.indexOf('started') - COLUMNS.indexOf('status');
  const staleBefore = Date.now() - STALE_MINUTES * 60 * 1000;
  for (let i = 0; i < block.length; i++) {
    const status = String(block[i][0]);
    const since = Date.parse(isoCell_(block[i][width - 1]) || isoCell_(block[i][iStarted]) || 0);
    if (status === 'waiting' || (status === 'making' && since < staleBefore)) return i + 2;
  }
  return 0;
}

function isoCell_(v) { return v instanceof Date ? v.toISOString() : String(v || ''); }

function claimNext_() {
  // Idle polls (every few seconds) must not touch the lock: a stuck call would block everyone.
  if (!nextRow_(getSheet_())) return null;
  const lock = LockService.getScriptLock();
  lock.waitLock(30000);
  try {
    const sheet = getSheet_();
    const row = nextRow_(sheet);  // look again: another caller may have taken it
    if (!row) return null;
    const song = readRow_(sheet, row);
    const now = new Date().toISOString();
    song.status = 'making';
    song.started = now;
    song.updated = now;
    song.progress = 'Starting';
    writeRow_(sheet, row, song);
    return workerJob_(song);
  } finally {
    lock.releaseLock();
  }
}

function saveUpload_(body) {
  const song = findSong_(body.id);
  if (!song) throw new Error('Song not found');
  if (song.status !== 'making') throw new Error('Song is not being made');
  const folder = DriveApp.getFolderById(PropertiesService.getScriptProperties().getProperty('FOLDER_ID'));
  const bytes = Utilities.base64Decode(String(body.b64 || ''));
  if (!bytes.length) throw new Error('Empty file');
  const ext = /^(mp3|wav|flac|ogg|opus|m4a)$/.test(body.ext) ? body.ext : 'mp3';
  const mime = { mp3: 'audio/mpeg', wav: 'audio/wav', flac: 'audio/flac', ogg: 'audio/ogg', opus: 'audio/ogg', m4a: 'audio/mp4' }[ext];
  const safeTitle = String(song.title || 'Song').replace(/[\\/:*?"<>|]+/g, ' ').trim().slice(0, 80) || 'Song';
  const name = safeTitle + ' (v' + ((Number(body.index) || 0) + 1) + ').' + ext;
  const file = folder.createFile(Utilities.newBlob(bytes, mime, name));
  return file.getId();
}

/** True once after the page asked for an update check. */
function takeCheckUpdate_() {
  const props = PropertiesService.getScriptProperties();
  const asked = props.getProperty('CHECK_UPDATE') === '1';
  if (asked) props.deleteProperty('CHECK_UPDATE');
  return asked;
}

function saveHeartbeat_(info) {
  const data = { at: new Date().toISOString(), info: sanitizeInfo_(info) };
  PropertiesService.getScriptProperties().setProperty('LAPTOP', JSON.stringify(data));
}

function sanitizeInfo_(info) {
  info = info || {};
  return {
    name: String(info.name || '').slice(0, 60),
    gpu: String(info.gpu || '').slice(0, 80),
    engine: String(info.engine || '').slice(0, 40),
    busy: !!info.busy,
    version: String(info.version || '').slice(0, 20),
    update: String(info.update || '').slice(0, 20),
    checked: String(info.checked || '').slice(0, 30)
  };
}

function laptopStatus_() {
  const raw = PropertiesService.getScriptProperties().getProperty('LAPTOP');
  if (!raw) return { online: false, lastSeen: null, info: {} };
  const data = JSON.parse(raw);
  const age = (Date.now() - Date.parse(data.at)) / 1000;
  return { online: age < ONLINE_SECONDS, lastSeen: data.at, info: data.info || {} };
}

// ---------------------------------------------------------------------------
// Sheet helpers
// ---------------------------------------------------------------------------

function getSheet_() {
  const id = PropertiesService.getScriptProperties().getProperty('SHEET_ID');
  if (!id) throw new Error('Setup has not been run yet. Run setup() in the Apps Script editor.');
  return SpreadsheetApp.openById(id).getSheetByName(SHEET_NAME);
}

function rowToSong_(row) {
  const song = {};
  COLUMNS.forEach(function (c, i) { song[c] = row[i]; });
  song.id = String(song.id);
  song.status = String(song.status);
  ['updated', 'started', 'created', 'finished'].forEach(function (k) { song[k] = isoCell_(song[k]); });
  song.instrumental = song.instrumental === true || String(song.instrumental).toUpperCase() === 'TRUE';
  return song;
}

function readRows_(sheet) {
  const last = sheet.getLastRow();
  if (last < 2) return [];
  return sheet.getRange(2, 1, last - 1, COLUMNS.length).getValues().map(rowToSong_);
}

function readRow_(sheet, rowNumber) {
  return rowToSong_(sheet.getRange(rowNumber, 1, 1, COLUMNS.length).getValues()[0]);
}

/** Row number of a song id (reads the id column only), or 0. */
function findRow_(sheet, id) {
  const last = sheet.getLastRow();
  if (last < 2) return 0;
  const ids = sheet.getRange(2, 1, last - 1, 1).getValues();
  for (let i = 0; i < ids.length; i++) {
    if (String(ids[i][0]) === String(id)) return i + 2;
  }
  return 0;
}

function readSongs_() {
  return readRows_(getSheet_());
}

function findSong_(id) {
  const sheet = getSheet_();
  const row = findRow_(sheet, id);
  return row ? readRow_(sheet, row) : null;
}

function writeRow_(sheet, rowNumber, song) {
  sheet.getRange(rowNumber, 1, 1, COLUMNS.length).setValues([COLUMNS.map(function (c) { return toCell_(song[c]); })]);
}

function updateSong_(id, change) {
  const lock = LockService.getScriptLock();
  lock.waitLock(30000);
  try {
    const sheet = getSheet_();
    const row = findRow_(sheet, id);
    if (!row) throw new Error('Song not found');
    const song = change(readRow_(sheet, row));
    song.updated = new Date().toISOString();
    writeRow_(sheet, row, song);
    return song;
  } finally {
    lock.releaseLock();
  }
}

// A leading ' makes Sheets keep text exactly as typed (so lyrics like "=..." or "TRUE"
// are never turned into formulas, numbers or dates). Sheets hides the ' itself.
function toCell_(v) {
  if (v === undefined || v === null) return '';
  if (typeof v === 'string' && v !== '') return "'" + v;
  return v;
}

function fromCell_(v) {
  return String(v === undefined || v === null ? '' : v);
}

// ---------------------------------------------------------------------------
// Shaping data
// ---------------------------------------------------------------------------

function cleanForm_(f) {
  const mode = f.mode === 'describe' ? 'describe' : 'write';
  const title = fromCell_(f.title).trim().slice(0, MAX_TITLE) || 'Untitled song';
  const style = fromCell_(f.style).trim().slice(0, MAX_STYLE);
  const lyrics = fromCell_(f.lyrics).replace(/\r\n/g, '\n').trim().slice(0, MAX_LYRICS);
  const description = fromCell_(f.description).trim().slice(0, MAX_DESCRIPTION);
  const instrumental = f.instrumental === true || f.instrumental === 'true';
  const language = LANGUAGES.indexOf(f.language) >= 0 ? f.language : 'auto';
  let duration = Math.round(Number(f.duration) || 150);
  duration = Math.max(30, Math.min(360, duration));
  const versions = Number(f.versions) === 2 ? 2 : 1;
  let bpm = Math.round(Number(f.bpm) || 0);
  bpm = bpm >= 30 && bpm <= 300 ? bpm : '';
  const key = /^[A-G](#|b|♯|♭)? (major|minor)$/.test(fromCell_(f.key)) ? f.key : '';

  if (mode === 'describe' && !description) throw new Error('Describe the song you want.');
  if (mode === 'write' && !style) throw new Error('Type a style, like "acoustic worship ballad, warm female vocal".');
  if (mode === 'write' && !instrumental && !lyrics) throw new Error('Add lyrics, or turn on Instrumental.');

  return {
    title: title, mode: mode, style: mode === 'write' ? style : '',
    lyrics: mode === 'write' && !instrumental ? lyrics : '',
    description: mode === 'describe' ? description : '',
    instrumental: instrumental, language: language, duration: duration,
    versions: versions, bpm: bpm, key: key
  };
}

function workerJob_(s) {
  return {
    id: s.id, title: fromCell_(s.title), mode: fromCell_(s.mode), style: fromCell_(s.style),
    lyrics: fromCell_(s.lyrics), description: fromCell_(s.description),
    instrumental: !!s.instrumental, language: fromCell_(s.language) || 'auto',
    duration: Number(s.duration) || 150, versions: Number(s.versions) || 1,
    bpm: Number(s.bpm) || null, key: fromCell_(s.key)
  };
}

function publicSong_(s) {
  let metas = {};
  try { metas = s.metas ? JSON.parse(s.metas) : {}; } catch (e) { metas = {}; }
  return {
    id: s.id, created: s.created, title: fromCell_(s.title), mode: fromCell_(s.mode),
    style: fromCell_(s.style), lyrics: fromCell_(s.lyrics), description: fromCell_(s.description),
    instrumental: !!s.instrumental, language: fromCell_(s.language), duration: Number(s.duration) || 0,
    versions: Number(s.versions) || 1, bpm: s.bpm === '' ? '' : Number(s.bpm), key: fromCell_(s.key),
    status: s.status, progress: fromCell_(s.progress), error: fromCell_(s.error),
    started: s.started, finished: s.finished,
    files: String(s.fileIds || '').split(',').filter(String).length,
    captionUsed: fromCell_(s.captionUsed), lyricsUsed: fromCell_(s.lyricsUsed), metas: metas
  };
}

function json_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}
