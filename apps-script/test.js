// Offline test of EpostaDogrulama.gs with fake SpreadsheetApp / UrlFetchApp.  Run: node apps-script/test.js
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');

function makeEnv({ grid, hunter, key = 'k123' }) {
  const alerts = [];
  const notes = {};
  const sheets = {};
  const fetched = [];

  function makeSheet(name, data) {
    const s = {
      name, data,
      getName: () => name,
      appendRow: (row) => data.push(row),
      getLastRow: () => data.length,
      getRange: (r, c, nr, nc) => ({
        getValues: () => data.slice(r - 1, r - 1 + nr).map((row) => row.slice(c - 1, c - 1 + nc)),
        setFontWeight: () => {},
      }),
      setFrozenRows: () => {},
    };
    sheets[name] = s;
    return s;
  }
  const main = makeSheet('Lider Takip', grid);
  const range = {
    getSheet: () => main,
    getDisplayValues: () => grid,
    getCell: (r, c) => ({
      setNote: (n) => { notes[`${r},${c}`] = n; },
      getA1Notation: () => String.fromCharCode(64 + c) + r,
    }),
  };
  const ctx = {
    SpreadsheetApp: {
      getUi: () => ({
        alert: (...a) => alerts.push(a.join(' | ')),
        ButtonSet: { OK: 'OK' },
        createMenu: () => ({ addItem() { return this; }, addSeparator() { return this; }, addToUi() {} }),
      }),
      getActiveRange: () => range,
      getActiveSpreadsheet: () => ({
        getSheetByName: (n) => sheets[n] || null,
        getSheets: () => Object.values(sheets),
        insertSheet: (n) => makeSheet(n, []),
      }),
    },
    PropertiesService: { getUserProperties: () => ({ getProperty: () => key, setProperty() {} }) },
    UrlFetchApp: {
      fetch: (url) => {
        fetched.push(url);
        const email = decodeURIComponent((url.match(/email=([^&]+)/) || [])[1] || '');
        const h = hunter(email, url);
        return { getResponseCode: () => h.code, getContentText: () => JSON.stringify(h.body) };
      },
    },
    Utilities: { sleep: () => {}, formatDate: (d) => d.toISOString().slice(0, 10) },
    Session: { getScriptTimeZone: () => 'Europe/Istanbul' },
  };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(__dirname, 'EpostaDogrulama.gs'), 'utf8'), ctx);
  return { ctx, alerts, notes, sheets, fetched };
}

const statusOf = { 'hello@fortelabs.com': 'valid', 'ryan@ryanholiday.net': 'accept_all', 'bad@nope.com': 'invalid' };
const okHunter = (email) => ({ code: 200, body: { data: { status: statusOf[email] || 'unknown', score: 90 } } });

// 1) verifies emails, ignores non-email text, flags broken syntax, writes notes + log, never touches values
{
  const grid = [
    ['hello@fortelabs.com', 'E-posta (Doğrudan)'],
    ['Ryan <ryan@ryanholiday.net>', 'bad@nope.com'],
    ['hello@fortelabs.com', 'broken@'],
  ];
  const before = JSON.stringify(grid);
  const env = makeEnv({ grid, hunter: okHunter });
  env.ctx.verifySelection();
  assert.strictEqual(JSON.stringify(grid), before, 'cell values must not change');
  assert.strictEqual(env.fetched.length, 3, 'duplicate address verified once');
  assert.match(env.notes['1,1'], /Geçerli/);
  assert.match(env.notes['3,1'], /Geçerli/);
  assert.match(env.notes['2,1'], /Riskli/);
  assert.match(env.notes['2,2'], /Geçersiz/);
  assert.match(env.notes['3,2'], /Hatalı yazım/);
  assert.strictEqual(env.notes['1,2'], undefined, 'plain text cell untouched');
  const log = env.sheets['Doğrulama Kayıtları'].data;
  assert.strictEqual(log.length, 1 + 3);
  assert.ok(env.alerts[0].includes("Hunter'a sorulan: 3"));
  assert.ok(env.fetched.every((u) => u.startsWith('https://api.hunter.io/v2/email-verifier?')));

  // 2) second run uses the log: no new Hunter calls
  env.fetched.length = 0;
  env.ctx.verifySelection();
  assert.strictEqual(env.fetched.length, 0, 'cached results reused');
  assert.ok(env.alerts[1].includes('Kayıttan gelen (kredi harcanmadı): 3'));
}

// 3) 202 (still verifying) is retried; out-of-credit stops with a clear message
{
  let n = 0;
  const env = makeEnv({
    grid: [['a@x.com'], ['b@y.com']],
    hunter: (email) => {
      if (email === 'a@x.com') return ++n < 2 ? { code: 202, body: {} } : { code: 200, body: { data: { status: 'valid', score: 99 } } };
      return { code: 403, body: { errors: [{ details: 'You have reached your monthly quota' }] } };
    },
  });
  env.ctx.verifySelection();
  assert.match(env.notes['1,1'], /Geçerli/);
  assert.strictEqual(env.notes['2,1'], undefined);
  assert.ok(env.alerts[0].includes('kredin bitmiş'));
}

// 4) per-run cap
{
  const grid = Array.from({ length: 30 }, (_, i) => [`p${i}@corp.com`]);
  const env = makeEnv({ grid, hunter: () => ({ code: 200, body: { data: { status: 'valid', score: 80 } } }) });
  env.ctx.verifySelection();
  assert.strictEqual(env.fetched.length, 25);
  assert.ok(env.alerts[0].includes('en fazla 25'));
}

// 5) missing key -> asks to set it, no calls
{
  const env = makeEnv({ grid: [['a@x.com']], hunter: okHunter, key: '' });
  env.ctx.verifySelection();
  assert.strictEqual(env.fetched.length, 0);
  assert.ok(env.alerts[0].includes('API anahtarını ayarla'));
}

console.log('all apps-script tests passed');
