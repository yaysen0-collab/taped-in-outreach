/**
 * @OnlyCurrentDoc
 *
 * E-posta doğrulama (Hunter.io) · Moda Gir / Taped In
 *
 * Kurulum: Uzantılar > Apps Script > bu kodun tamamını yapıştır > Kaydet > tabloyu yenile.
 * Kullanım: e-posta hücrelerini seç > menü "✉️ E-posta Doğrulama" > "Seçili hücreleri doğrula".
 *
 * - Sonuç her hücreye NOT olarak yazılır; hücre değeri, renk ve sütunlar değişmez.
 * - Tüm sonuçlar "Doğrulama Kayıtları" sekmesinde birikir.
 * - Son 90 günde doğrulanmış adres tekrar sorgulanmaz (Hunter kredisi harcanmaz).
 * - Bu dosya hiç e-posta göndermez.
 */

const HUNTER_BASE = 'https://api.hunter.io/v2';
const LOG_SHEET_NAME = 'Doğrulama Kayıtları';
const CACHE_DAYS = 90;
const MAX_PER_RUN = 25; // Apps Script bir çalıştırmada en fazla 6 dakika çalışır
const EMAIL_RE = /[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}/;

const RESULTS = {
  valid: { label: '✅ Geçerli', advice: 'Gönderebilirsin.' },
  accept_all: { label: '⚠️ Riskli (catch-all)', advice: 'Sunucu her adresi kabul ediyor; adresin gerçekten var olduğu kesin değil.' },
  webmail: { label: '⚠️ Webmail', advice: 'Gmail/Outlook gibi bir adres; kesin doğrulanamıyor.' },
  unknown: { label: '❔ Bilinmiyor', advice: 'Karşı sunucu cevap vermedi; birkaç gün sonra tekrar dene.' },
  invalid: { label: '❌ Geçersiz', advice: 'Gönderme: mail geri döner (bounce).' },
  disposable: { label: '❌ Tek kullanımlık adres', advice: 'Gönderme.' },
  syntax: { label: '❌ Hatalı yazım', advice: 'Adresin yazımını kontrol et.' },
};

// ------------------------------------------------------------------ menü
function onOpen() {
  SpreadsheetApp.getUi()
    .createMenu('✉️ E-posta Doğrulama')
    .addItem('Seçili hücreleri doğrula', 'verifySelection')
    .addItem('Hunter kredimi göster', 'showCredits')
    .addSeparator()
    .addItem('Hunter API anahtarını ayarla', 'setApiKey')
    .addToUi();
}

function setApiKey() {
  const ui = SpreadsheetApp.getUi();
  const r = ui.prompt('Hunter API anahtarı', 'hunter.io > API sayfasındaki anahtarı yapıştır:', ui.ButtonSet.OK_CANCEL);
  if (r.getSelectedButton() !== ui.Button.OK) return;
  const key = r.getResponseText().trim();
  if (!key) return;
  PropertiesService.getUserProperties().setProperty('HUNTER_API_KEY', key);
  ui.alert('Kaydedildi. Anahtar sadece senin Google hesabında saklanır; tabloda görünmez.');
}

function getKey_() {
  return PropertiesService.getUserProperties().getProperty('HUNTER_API_KEY') || '';
}

// ------------------------------------------------------------------ doğrulama
function verifySelection() {
  const ui = SpreadsheetApp.getUi();
  const key = getKey_();
  if (!key) {
    ui.alert('Önce menüden "Hunter API anahtarını ayarla"yı seç.');
    return;
  }
  const range = SpreadsheetApp.getActiveRange();
  if (!range) {
    ui.alert('Önce e-posta adreslerinin olduğu hücreleri seç.');
    return;
  }
  const sheet = range.getSheet();
  if (sheet.getName() === LOG_SHEET_NAME) {
    ui.alert('Kayıt sekmesinde değil, e-postaların olduğu sekmede hücre seç.');
    return;
  }

  // Seçimdeki her hücreden e-posta adresini çıkar ("Ad <a@b.com>" gibi metinler de olur)
  const values = range.getDisplayValues();
  const cells = [];
  for (let i = 0; i < values.length; i++) {
    for (let j = 0; j < values[i].length; j++) {
      const text = String(values[i][j] || '');
      const m = text.match(EMAIL_RE);
      if (m) cells.push({ r: i + 1, c: j + 1, email: m[0].toLowerCase() });
      else if (text.indexOf('@') !== -1) cells.push({ r: i + 1, c: j + 1, email: text.trim().toLowerCase(), syntax: true });
    }
  }
  if (!cells.length) {
    ui.alert('Seçili hücrelerde e-posta adresi bulunamadı.');
    return;
  }

  const log = openLog_();
  const now = new Date();
  const results = {};
  let apiCalls = 0;
  let fromCache = 0;
  let stopReason = '';

  for (let k = 0; k < cells.length; k++) {
    const cell = cells[k];
    const email = cell.email;
    if (results[email]) continue;
    if (cell.syntax) {
      results[email] = { status: 'syntax', score: '', date: now };
      continue;
    }
    const cached = log.map[email];
    if (cached && (now - cached.date) / 864e5 < CACHE_DAYS) {
      results[email] = cached;
      fromCache++;
      continue;
    }
    if (apiCalls >= MAX_PER_RUN) {
      stopReason = 'Bir seferde en fazla ' + MAX_PER_RUN + ' yeni adres doğrulanır. Kalanlar için aynı seçimle tekrar çalıştır; doğrulananlar atlanır.';
      break;
    }
    try {
      const v = hunterVerify_(key, email);
      apiCalls++;
      results[email] = { status: v.status, score: v.score, date: now };
      log.sheet.appendRow([email, labelOf_(v.status), v.status, v.score, now, sheet.getName(), range.getCell(cell.r, cell.c).getA1Notation()]);
    } catch (e) {
      stopReason = e.message;
      break;
    }
  }

  // Sonucu hücre notu olarak yaz (değer, renk ve sütunlar değişmez)
  const counts = {};
  cells.forEach(function (cell) {
    const r = results[cell.email];
    if (!r) return;
    const info = RESULTS[r.status] || RESULTS.unknown;
    counts[info.label] = (counts[info.label] || 0) + 1;
    range.getCell(cell.r, cell.c).setNote(
      info.label + '\n' +
      (r.score !== '' && r.score !== undefined ? 'Skor: ' + r.score + '/100\n' : '') +
      info.advice + '\n' +
      'Kontrol: ' + formatDate_(r.date)
    );
  });

  const lines = Object.keys(counts).map(function (k) { return k + ': ' + counts[k]; });
  ui.alert(
    'Doğrulama sonucu',
    lines.join('\n') +
      '\n\nHunter\'a sorulan: ' + apiCalls + ' · Kayıttan gelen (kredi harcanmadı): ' + fromCache +
      (stopReason ? '\n\n' + stopReason : '') +
      '\n\nAyrıntılar hücre notlarında ve "' + LOG_SHEET_NAME + '" sekmesinde.',
    ui.ButtonSet.OK
  );
}

function hunterVerify_(key, email) {
  const url = HUNTER_BASE + '/email-verifier?email=' + encodeURIComponent(email) + '&api_key=' + encodeURIComponent(key);
  for (let attempt = 0; attempt < 5; attempt++) {
    const res = UrlFetchApp.fetch(url, { muteHttpExceptions: true });
    const code = res.getResponseCode();
    if (code === 202) { // Hunter doğrulamayı hâlâ yapıyor
      Utilities.sleep(3000 * (attempt + 1));
      continue;
    }
    if (code === 429) { // çok hızlı istek
      Utilities.sleep(2000 * (attempt + 1));
      continue;
    }
    let body = {};
    try { body = JSON.parse(res.getContentText()); } catch (e) { body = {}; }
    if (code === 401) throw new Error('Hunter API anahtarı geçersiz. Menüden "Hunter API anahtarını ayarla" ile yeniden gir.');
    if (code === 402 || code === 403) throw new Error('Hunter kredin bitmiş ya da hesap kısıtlı: ' + errText_(body));
    if (code >= 400) throw new Error('Hunter hatası (' + code + '): ' + errText_(body));
    const d = body.data || {};
    return { status: String(d.status || 'unknown').toLowerCase(), score: d.score === undefined || d.score === null ? '' : d.score };
  }
  throw new Error('Hunter şu an cevap vermiyor; birkaç dakika sonra tekrar dene.');
}

function showCredits() {
  const ui = SpreadsheetApp.getUi();
  const key = getKey_();
  if (!key) {
    ui.alert('Önce menüden "Hunter API anahtarını ayarla"yı seç.');
    return;
  }
  const res = UrlFetchApp.fetch(HUNTER_BASE + '/account?api_key=' + encodeURIComponent(key), { muteHttpExceptions: true });
  let body = {};
  try { body = JSON.parse(res.getContentText()); } catch (e) { body = {}; }
  if (res.getResponseCode() >= 400) {
    ui.alert('Hunter hatası: ' + errText_(body));
    return;
  }
  const d = body.data || {};
  const v = (d.requests && d.requests.verifications) || {};
  ui.alert('Hunter kredisi', 'Plan: ' + (d.plan_name || '?') + '\nBu ay kullanılan doğrulama: ' + v.used + ' / ' + v.available +
    (d.reset_date ? '\nYenilenme tarihi: ' + d.reset_date : ''), ui.ButtonSet.OK);
}

// ------------------------------------------------------------------ kayıt sekmesi
function openLog_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sheet = ss.getSheetByName(LOG_SHEET_NAME);
  if (!sheet) {
    sheet = ss.insertSheet(LOG_SHEET_NAME, ss.getSheets().length);
    sheet.appendRow(['E-posta', 'Sonuç', 'Hunter durumu', 'Skor', 'Tarih', 'Sekme', 'Hücre']);
    sheet.getRange(1, 1, 1, 7).setFontWeight('bold');
    sheet.setFrozenRows(1);
  }
  const map = {};
  const last = sheet.getLastRow();
  if (last > 1) {
    const rows = sheet.getRange(2, 1, last - 1, 5).getValues();
    rows.forEach(function (r) {
      const email = String(r[0] || '').toLowerCase();
      const date = r[4] instanceof Date ? r[4] : new Date(r[4]);
      if (!email || isNaN(date)) return;
      if (!map[email] || map[email].date < date) map[email] = { status: String(r[2]), score: r[3], date: date };
    });
  }
  return { sheet: sheet, map: map };
}

// ------------------------------------------------------------------ yardımcılar
function labelOf_(status) {
  return (RESULTS[status] || RESULTS.unknown).label;
}

function errText_(body) {
  const errs = (body && body.errors) || [];
  return errs.map(function (e) { return e.details || e.id || ''; }).join('; ') || 'bilinmeyen hata';
}

function formatDate_(d) {
  return Utilities.formatDate(d, Session.getScriptTimeZone(), 'dd.MM.yyyy');
}
