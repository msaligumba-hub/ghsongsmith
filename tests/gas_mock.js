// Runs Code.gs in Node with in-memory stand-ins for the Apps Script services,
// and serves it over HTTP the way a deployed web app would:
//   POST /exec        -> doPost, answered with a 302 redirect (like Google does)
//   GET  /echo?id=..  -> the redirected answer
//   POST /rpc/<fn>    -> page functions (stand-in for google.script.run), JSON array of args
//   GET  /            -> doGet's HTML
const fs = require('fs');
const http = require('http');
const vm = require('vm');
const crypto = require('crypto');

const CODE = process.argv[2];
const HTML = process.argv[3];
const PORT = Number(process.argv[4] || 18080);
const PIN = process.argv[5] || '4321';

// ---------- stand-ins ----------
const props = {};
const PropertiesService = { getScriptProperties: () => ({
  getProperty: k => (k in props ? props[k] : null),
  setProperty: (k, v) => { props[k] = String(v); },
  deleteProperty: k => { delete props[k]; },
}) };

let lockHeld = false;
const LockService = { getScriptLock: () => ({
  waitLock: () => { if (lockHeld) throw new Error('lock busy'); lockHeld = true; },
  releaseLock: () => { lockHeld = false; },
}) };

// Sheets: store what Sheets would store. A leading ' is a text marker and is dropped.
function sheetValue(v) {
  if (typeof v === 'string' && v.startsWith("'")) return v.slice(1);
  if (v === true || v === false || typeof v === 'number') return v;
  if (v === '') return '';
  // Sheets turns ISO-looking strings into dates and numeric strings into numbers.
  if (typeof v === 'string' && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z$/.test(v)) return new Date(v);
  if (typeof v === 'string' && /^-?\d+(\.\d+)?$/.test(v)) return Number(v);
  if (typeof v === 'string' && /^(TRUE|FALSE)$/i.test(v)) return v.toUpperCase() === 'TRUE';
  return v;
}
function makeSheet(name) {
  const rows = [];
  const sheet = {
    rows, name,
    setName: n => { sheet.name = n; },
    getLastRow: () => rows.length,
    setFrozenRows: () => {},
    appendRow: r => { rows.push(r.map(sheetValue)); },
    getRange: (row, col, nr, nc) => ({
      setValues: vals => {
        for (let i = 0; i < nr; i++) {
          rows[row - 1 + i] = rows[row - 1 + i] || [];
          for (let j = 0; j < nc; j++) rows[row - 1 + i][col - 1 + j] = sheetValue(vals[i][j]);
        }
      },
      getValues: () => {
        const out = [];
        for (let i = 0; i < nr; i++) {
          const r = rows[row - 1 + i] || [];
          const o = [];
          for (let j = 0; j < nc; j++) o.push(r[col - 1 + j] === undefined ? '' : r[col - 1 + j]);
          out.push(o);
        }
        return out;
      },
    }),
  };
  return sheet;
}
const spreadsheets = {};
const SpreadsheetApp = {
  create: name => {
    const id = 'ss_' + crypto.randomBytes(4).toString('hex');
    const s1 = makeSheet('Sheet1');
    spreadsheets[id] = { id, name, sheets: [s1] };
    return SpreadsheetApp.openById(id);
  },
  openById: id => {
    const ss = spreadsheets[id];
    if (!ss) throw new Error('no spreadsheet ' + id);
    return {
      getId: () => id, getUrl: () => 'https://docs.google.com/spreadsheets/d/' + id,
      getSheets: () => ss.sheets,
      getSheetByName: n => ss.sheets.find(s => s.name === n) || null,
    };
  },
};

const files = {};
const folders = {};
function blob(bytes, mime, name) {
  return { bytes, mime, name, getBytes: () => bytes, getContentType: () => mime, getName: () => name };
}
const DriveApp = {
  createFolder: name => {
    const id = 'fo_' + crypto.randomBytes(4).toString('hex');
    folders[id] = { name, files: [] };
    return DriveApp.getFolderById(id);
  },
  getFolderById: id => {
    if (!folders[id]) throw new Error('no folder');
    return {
      getId: () => id, getUrl: () => 'https://drive.google.com/drive/folders/' + id,
      createFile: b => {
        const fid = 'fi_' + crypto.randomBytes(4).toString('hex');
        files[fid] = { blob: b, trashed: false, folder: id };
        folders[id].files.push(fid);
        return { getId: () => fid };
      },
    };
  },
  getFileById: id => {
    const f = files[id];
    if (!f) throw new Error('no file');
    return { getName: () => f.blob.name, getBlob: () => f.blob, setTrashed: t => { f.trashed = t; } };
  },
};

const Utilities = {
  getUuid: () => crypto.randomUUID(),
  base64Encode: bytes => Buffer.from(bytes).toString('base64'),
  base64Decode: s => Array.from(Buffer.from(s, 'base64')).map(b => (b > 127 ? b - 256 : b)),
  newBlob: (bytes, mime, name) => blob(Buffer.from(bytes.map(b => (b < 0 ? b + 256 : b))), mime, name),
};
const logs = [];
const Logger = { log: m => { logs.push(String(m)); } };
const ContentService = {
  MimeType: { JSON: 'application/json' },
  createTextOutput: text => ({ text, setMimeType() { return this; } }),
};
const HtmlService = {
  createHtmlOutputFromFile: () => ({ html: fs.readFileSync(HTML, 'utf8'), setTitle() { return this; }, addMetaTag() { return this; } }),
};

const ctx = vm.createContext({
  PropertiesService, LockService, SpreadsheetApp, DriveApp, Utilities, Logger, ContentService, HtmlService,
  console, Date, JSON, Math, String, Number, Object, Array, Error, RegExp,
});
// Set the PIN the way the user would: by editing the constant.
let code = fs.readFileSync(CODE, 'utf8');
code = code.replace("const SITE_PIN = 'change-me';", "const SITE_PIN = '" + PIN + "';");
vm.runInContext(code, ctx, { filename: 'Code.gs' });

const key = vm.runInContext('setup()', ctx);
fs.writeFileSync(process.env.KEY_FILE || '/tmp/songsmith_key', key);

// ---------- HTTP ----------
const answers = {};
const server = http.createServer((req, res) => {
  let body = '';
  req.on('data', c => { body += c; });
  req.on('end', () => {
    try {
      const url = new URL(req.url, 'http://x');
      if (req.method === 'POST' && url.pathname === '/exec') {
        const out = ctx.doPost({ postData: { contents: body } });
        const id = crypto.randomBytes(6).toString('hex');
        answers[id] = out.text;
        res.writeHead(302, { Location: '/echo?id=' + id });
        return res.end();
      }
      if (req.method === 'GET' && url.pathname === '/echo') {
        const t = answers[url.searchParams.get('id')];
        res.writeHead(t ? 200 : 404, { 'Content-Type': 'application/json' });
        return res.end(t || '{}');
      }
      if (req.method === 'POST' && url.pathname.startsWith('/rpc/')) {
        const fn = url.pathname.slice(5);
        if (!/^api[A-Z]\w+$/.test(fn) || typeof ctx[fn] !== 'function') throw new Error('no such function');
        const args = JSON.parse(body || '[]');
        try {
          const result = ctx[fn].apply(null, args);
          res.writeHead(200, { 'Content-Type': 'application/json' });
          return res.end(JSON.stringify({ ok: true, result }));
        } catch (e) {
          res.writeHead(200, { 'Content-Type': 'application/json' });
          return res.end(JSON.stringify({ ok: false, error: e.message }));
        }
      }
      if (req.method === 'GET' && url.pathname === '/debug') {
        res.writeHead(200, { 'Content-Type': 'application/json' });
        return res.end(JSON.stringify({ props, sheet: Object.values(spreadsheets)[0].sheets[0].rows, files: Object.fromEntries(Object.entries(files).map(([k, v]) => [k, { name: v.blob.name, size: v.blob.bytes.length, trashed: v.trashed }])), logs }));
      }
      if (req.method === 'GET' && url.pathname === '/') {
        res.writeHead(200, { 'Content-Type': 'text/html' });
        return res.end(ctx.doGet().html);
      }
      res.writeHead(404); res.end();
    } catch (e) {
      res.writeHead(500); res.end(String(e && e.stack || e));
    }
  });
});
server.listen(PORT, '127.0.0.1', () => console.log('gas mock on ' + PORT));
