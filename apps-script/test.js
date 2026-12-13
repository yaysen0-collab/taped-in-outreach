// Offline test of EpostaDogrulama.gs with fake SpreadsheetApp / UrlFetchApp.  Run: node apps-script/test.js
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');

// Fake services. dns: domain -> 'mx' | 'a' | 'nx'; reoon/hunter: (email) -> {code, body}
function makeEnv({ grid, dns = {}, reoon, hunter, finder = () => ({ code: 200, body: { data: {} } }), finderRows = null, keys = { REOON_API_KEY: 'r1', HUNTER_API_KEY: 'h1' }, log = null }) {
  const alerts = [];
  const notes = {};
  const sheets = {};
  const calls = { dns: 0, reoon: 0, hunter: 0 };

  function makeSheet(name, data) {
    const s = {
      data,
      getName: () => name,
      appendRow: (row) => data.push(row),
      getLastRow: () => data.length,
      getLastColumn: () => (data[0] || []).length,
      getRange: (r, c, nr, nc) => {
        const rg = {
          getValues: () => data.slice(r - 1, r - 1 + nr).map((row) => row.slice(c - 1, c - 1 + nc)),
          setValues: (v) => { v.forEach((row, i) => { data[r - 1 + i] = row.slice(); }); return rg; },
          setFontWeight: () => rg,
        };
        return rg;
      },
      setFrozenRows: () => {},
    };
    sheets[name] = s;
    return s;
  }
  const main = makeSheet('Lider Takip', grid);
  if (log) makeSheet('Doğrulama Kayıtları', log);
  if (finderRows) makeSheet('Adres Bul', finderRows);
  const range = {
    getSheet: () => main,
    getDisplayValues: () => grid,
    getCell: (r, c) => ({
      setNote: (n) => { notes[`${r},${c}`] = n; },
      getA1Notation: () => String.fromCharCode(64 + c) + r,
    }),
  };
  const reply = (h) => ({ getResponseCode: () => h.code, getContentText: () => (typeof h.body === 'string' ? h.body : JSON.stringify(h.body)) });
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
    PropertiesService: { getUserProperties: () => ({ getProperty: (k) => keys[k] || null, setProperty() {} }) },
    UrlFetchApp: {
      fetch: (url) => {
        const q = (name) => decodeURIComponent((url.match(new RegExp(name + '=([^&]+)')) || [])[1] || '');
        if (url.startsWith('https://dns.google/resolve')) {
          calls.dns++;
          const kind = dns[q('name')] || 'mx';
          const type = q('type');
          if (kind === 'nx') return reply({ code: 200, body: { Status: 3 } });
          if (type === 'MX') return reply({ code: 200, body: { Status: 0, Answer: kind === 'mx' ? [{ type: 15 }] : [] } });
          return reply({ code: 200, body: { Status: 0, Answer: kind === 'a' ? [{ type: 1 }] : [] } });
        }
        if (url.startsWith('https://emailverifier.reoon.com/api/v1/verify')) { calls.reoon++; return reply(reoon(q('email'))); }
        if (url.startsWith('https://api.hunter.io/v2/email-verifier')) { calls.hunter++; return reply(hunter(q('email'))); }
        if (url.startsWith('https://api.hunter.io/v2/email-finder')) {
          calls.finder = (calls.finder || 0) + 1;
          calls.finderUrls = (calls.finderUrls || []).concat(url);
          return reply(finder({ domain: q('domain'), company: q('company'), first: q('first_name'), last: q('last_name') }));
        }
        throw new Error('unexpected url ' + url);
      },
    },
    Utilities: { sleep: () => {}, formatDate: (d) => d.toISOString().slice(0, 10) },
    Session: { getScriptTimeZone: () => 'Europe/Istanbul' },
  };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(__dirname, 'EpostaDogrulama.gs'), 'utf8'), ctx);
  return { ctx, alerts, notes, sheets, calls };
}

const reoonStatus = { 'hello@fortelabs.com': 'safe', 'ryan@ryanholiday.net': 'catch_all', 'bad@corp.com': 'invalid', 'info@corp.com': 'role_account' };
const reoonOk = (email) => ({ code: 200, body: { email, status: reoonStatus[email] || 'unknown', overall_score: 95 } });
const hunterOk = () => ({ code: 200, body: { data: { status: 'valid', score: 90 } } });

// 1) free checks first, Reoon for the rest, Hunter untouched; values never change
{
  const grid = [
    ['hello@fortelabs.com', 'E-posta (Doğrudan)'],
    ['Ryan <ryan@ryanholiday.net>', 'bad@corp.com'],
    ['someone@gmail.com', 'x@deadcompany.io'],
    ['hello@fortelabs.com', 'broken@'],
    ['info@corp.com', ''],
  ];
  const before = JSON.stringify(grid);
  const env = makeEnv({ grid, dns: { 'deadcompany.io': 'nx' }, reoon: reoonOk, hunter: hunterOk });
  env.ctx.verifySelection();
  assert.strictEqual(JSON.stringify(grid), before, 'cell values must not change');
  assert.strictEqual(env.calls.reoon, 4, 'fortelabs (once), ryan, bad, info');
  assert.strictEqual(env.calls.hunter, 0);
  assert.match(env.notes['1,1'], /Geçerli/);
  assert.match(env.notes['4,1'], /Geçerli/);
  assert.match(env.notes['2,1'], /catch-all/);
  assert.match(env.notes['2,2'], /Geçersiz/);
  assert.match(env.notes['3,1'], /Webmail/);
  assert.match(env.notes['3,2'], /Domain mail almıyor/);
  assert.match(env.notes['4,2'], /Hatalı yazım/);
  assert.match(env.notes['5,1'], /Genel adres/);
  assert.strictEqual(env.notes['1,2'], undefined, 'plain text untouched');
  const log = env.sheets['Doğrulama Kayıtları'].data;
  assert.strictEqual(JSON.stringify(log[0]), JSON.stringify(['E-posta', 'Sonuç', 'Durum', 'Skor', 'Tarih', 'Sekme', 'Hücre', 'Servis']));
  assert.strictEqual(log.length, 1 + 6);
  assert.ok(env.alerts[0].includes('Reoon 4 · Hunter 0'), env.alerts[0]);

  // 2) second run: everything from the log, no API or DNS calls
  const before2 = { ...env.calls };
  env.ctx.verifySelection();
  assert.deepStrictEqual(env.calls, before2, 'cached results reused');
  assert.ok(env.alerts[1].includes('daha önce doğrulanmış 6'), env.alerts[1]);
}

// 3) Reoon out of credits -> falls back to Hunter for the rest of the run
{
  const env = makeEnv({
    grid: [['a@x.com'], ['b@y.com'], ['c@z.com']],
    reoon: () => ({ code: 200, body: { status: 'error', reason: 'Not enough credits' } }),
    hunter: hunterOk,
  });
  env.ctx.verifySelection();
  assert.strictEqual(env.calls.reoon, 1, 'Reoon tried once, then skipped');
  assert.strictEqual(env.calls.hunter, 3);
  assert.match(env.notes['3,1'], /Geçerli/);
  assert.ok(env.alerts[0].includes('Not enough credits'), env.alerts[0]);
}

// 4) unexpected Reoon response is never turned into a result
{
  const env = makeEnv({ grid: [['a@x.com']], reoon: () => ({ code: 200, body: '<html>oops</html>' }), hunter: hunterOk });
  env.ctx.verifySelection();
  assert.strictEqual(env.calls.hunter, 1);
  assert.ok(env.alerts[0].includes('beklenmeyen yanıt'));
}

// 5) both services unusable -> clear message, nothing invented
{
  const env = makeEnv({
    grid: [['a@x.com'], ['b@y.com']],
    reoon: () => ({ code: 401, body: { status: 'error', reason: 'Invalid API key' } }),
    hunter: () => ({ code: 403, body: { errors: [{ details: 'You have reached your monthly quota' }] } }),
  });
  env.ctx.verifySelection();
  assert.strictEqual(env.notes['1,1'], undefined);
  assert.ok(env.alerts[0].includes('ikisi de kullanılamıyor'));
  assert.ok(env.alerts[0].includes('Invalid API key') && env.alerts[0].includes('monthly quota'));
}

// 6) only Hunter key set (old setup keeps working); Hunter 202 retried
{
  let n = 0;
  const env = makeEnv({
    grid: [['a@x.com']], keys: { HUNTER_API_KEY: 'h1' },
    reoon: () => { throw new Error('must not call Reoon'); },
    hunter: () => (++n < 2 ? { code: 202, body: {} } : hunterOk()),
  });
  env.ctx.verifySelection();
  assert.match(env.notes['1,1'], /Geçerli/);
}

// 7) per-run cap applies to paid calls only; one DNS lookup per domain
{
  const grid = Array.from({ length: 30 }, (_, i) => [`p${i}@corp.com`]);
  const env = makeEnv({ grid, reoon: () => ({ code: 200, body: { status: 'safe' } }), hunter: hunterOk });
  env.ctx.verifySelection();
  assert.strictEqual(env.calls.reoon, 25);
  assert.strictEqual(env.calls.dns, 1, 'MX looked up once for corp.com');
  assert.ok(env.alerts[0].includes('en fazla 25'));
}

// 8) old 7-column log from the first version is upgraded and still used as cache
{
  const old = [['E-posta', 'Sonuç', 'Hunter durumu', 'Skor', 'Tarih', 'Sekme', 'Hücre'],
    ['a@x.com', '✅ Geçerli', 'valid', 91, new Date(), 'Lider Takip', 'A1']];
  const env = makeEnv({ grid: [['a@x.com']], log: old, reoon: reoonOk, hunter: hunterOk });
  env.ctx.verifySelection();
  assert.strictEqual(env.calls.reoon + env.calls.hunter, 0);
  assert.strictEqual(old[0][7], 'Servis');
  assert.match(env.notes['1,1'], /Geçerli/);
}

// 9) no keys at all
{
  const env = makeEnv({ grid: [['a@x.com']], keys: {}, reoon: reoonOk, hunter: hunterOk });
  env.ctx.verifySelection();
  assert.strictEqual(env.calls.reoon + env.calls.hunter + env.calls.dns, 0);
  assert.ok(env.alerts[0].includes('API anahtarını ayarla'));
}

// 10) finder: creates the tab on first run, then fills only empty rows; titles stripped; domain vs company
{
  const env0 = makeEnv({ grid: [['x']], reoon: reoonOk, hunter: hunterOk });
  env0.ctx.findAddresses();
  assert.strictEqual(JSON.stringify(env0.sheets['Adres Bul'].data[0]), JSON.stringify(['Ad Soyad', 'Şirket / Web sitesi', 'E-posta', 'Güven', 'Kaynak', 'Durum', 'Tarih']));
  assert.ok(env0.alerts[0].includes('oluşturuldu'));

  const rows = [
    ['Ad Soyad', 'Şirket / Web sitesi', 'E-posta', 'Güven', 'Kaynak', 'Durum', 'Tarih'],
    ['Tiago Forte', 'https://www.fortelabs.com/about', '', '', '', '', ''],
    ['Prof. Dr. Cem Say', 'Boğaziçi Üniversitesi', '', '', '', '', ''],
    ['Ryan Holiday', 'ryanholiday.net', 'ryan@ryanholiday.net', '', 'resmi site', 'Web\'de bulundu', ''],
    ['Nobody Here', 'unknown.org', '', '', '', '', ''],
    ['Low Score', 'lowco.com', '', '', '', '', ''],
  ];
  const env = makeEnv({
    grid: [['x']], finderRows: rows, reoon: reoonOk, hunter: hunterOk,
    finder: (p) => {
      if (p.domain === 'fortelabs.com') return { code: 200, body: { data: { email: 'tiago@fortelabs.com', score: 96, sources: [{ uri: 'https://fortelabs.com/team' }] } } };
      if (p.company === 'Boğaziçi Üniversitesi') return { code: 200, body: { data: { email: 'cem.say@bogazici.edu.tr', score: 88, sources: [] } } };
      if (p.domain === 'lowco.com') return { code: 200, body: { data: { email: 'l@lowco.com', score: 40 } } };
      return { code: 404, body: { errors: [{ details: 'No result' }] } };
    },
  });
  env.ctx.findAddresses();
  const d = env.sheets['Adres Bul'].data;
  assert.strictEqual(env.calls.finder, 4, 'filled row (Ryan) skipped');
  assert.ok(env.calls.finderUrls.some((u) => u.includes('first_name=Cem') && u.includes('last_name=Say') && u.includes('company=')), 'titles stripped, company used');
  assert.ok(env.calls.finderUrls.some((u) => u.includes('domain=fortelabs.com')), 'URL cleaned to domain');
  assert.strictEqual(d[1][2], 'tiago@fortelabs.com');
  assert.strictEqual(d[1][4], 'https://fortelabs.com/team');
  assert.strictEqual(d[1][5], 'Bulundu (Hunter)');
  assert.strictEqual(d[2][2], 'cem.say@bogazici.edu.tr');
  assert.strictEqual(d[2][4], 'Hunter (tahmin)');
  assert.strictEqual(d[3][2], 'ryan@ryanholiday.net', 'pasted row untouched');
  assert.strictEqual(d[4][5], 'Bulunamadı (Hunter)');
  assert.ok(d[5][5].startsWith('Düşük güven'));
  assert.ok(env.alerts[0].includes('Bulunan: 3 · Bulunamayan: 1'), env.alerts[0]);

  // re-run: nothing left to search (not-found rows are not re-spent)
  env.ctx.findAddresses();
  assert.strictEqual(env.calls.finder, 4);
}

// 11) finder stops cleanly when out of searches
{
  const rows = [['Ad Soyad', 'Şirket / Web sitesi', 'E-posta', 'Güven', 'Kaynak', 'Durum', 'Tarih'], ['A B', 'a.com', '', '', '', '', ''], ['C D', 'c.com', '', '', '', '', '']];
  const env = makeEnv({ grid: [['x']], finderRows: rows, reoon: reoonOk, hunter: hunterOk,
    finder: () => ({ code: 403, body: { errors: [{ details: 'You have reached your monthly quota' }] } }) });
  env.ctx.findAddresses();
  assert.strictEqual(env.calls.finder, 1);
  assert.strictEqual(rows[1][5], '');
  assert.ok(env.alerts[0].includes('monthly quota'));
}

console.log('all apps-script tests passed');
