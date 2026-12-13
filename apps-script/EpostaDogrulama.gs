/**
 * @OnlyCurrentDoc
 *
 * E-posta doğrulama · Moda Gir / Taped In
 *
 * Kurulum: Uzantılar > Apps Script > bu kodun tamamını yapıştır > Kaydet > tabloyu yenile.
 * Kullanım: e-posta hücrelerini seç > menü "✉️ E-posta Doğrulama" > "Seçili hücreleri doğrula".
 *
 * Kredi tasarrufu için sıra:
 *   1. Ücretsiz: yazım kontrolü, Gmail/Outlook gibi webmail adresleri (zaten kesin doğrulanamaz),
 *      domain'in mail alıp almadığı (DNS MX kaydı, dns.google üzerinden).
 *   2. Reoon (günlük ücretsiz krediler), bitince / anahtar yoksa:
 *   3. Hunter.io (aylık ücretsiz krediler).
 *   Son 90 günde doğrulanan adres tekrar sorgulanmaz.
 *
 * Sonuç hücreye NOT olarak yazılır (değer, renk, sütun değişmez) ve "Doğrulama Kayıtları" sekmesine eklenir.
 * Bu dosya hiç e-posta göndermez.
 */

const HUNTER_BASE = 'https://api.hunter.io/v2';
const REOON_BASE = 'https://emailverifier.reoon.com/api/v1';
const DOH_URL = 'https://dns.google/resolve';
const LOG_SHEET_NAME = 'Doğrulama Kayıtları';
const LOG_HEADERS = ['E-posta', 'Sonuç', 'Durum', 'Skor', 'Tarih', 'Sekme', 'Hücre', 'Servis'];
const CACHE_DAYS = 90;
const MAX_PER_RUN = 25; // Apps Script bir çalıştırmada en fazla 6 dakika çalışır
const SKIP_WEBMAIL = true; // Gmail/Outlook adreslerine kredi harcama
const EMAIL_RE = /[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}/;
const WEBMAIL = [
  'gmail.com', 'googlemail.com', 'outlook.com', 'hotmail.com', 'hotmail.com.tr', 'live.com', 'msn.com',
  'yahoo.com', 'yahoo.co.uk', 'ymail.com', 'icloud.com', 'me.com', 'mac.com', 'aol.com',
  'yandex.com', 'yandex.com.tr', 'yandex.ru', 'proton.me', 'protonmail.com', 'gmx.com', 'gmx.de', 'mail.ru',
];

const RESULTS = {
  valid: { label: '✅ Geçerli', advice: 'Gönderebilirsin.' },
  role: { label: '⚠️ Genel adres (info@, hello@…)', advice: 'Mail ulaşır ama bir kişiye değil, ortak kutuya gider.' },
  accept_all: { label: '⚠️ Riskli (catch-all)', advice: 'Sunucu her adresi kabul ediyor; adresin gerçekten var olduğu kesin değil.' },
  inbox_full: { label: '⚠️ Gelen kutusu dolu', advice: 'Şu an mail kabul etmiyor; daha sonra tekrar dene.' },
  webmail: { label: '⚠️ Webmail (Gmail/Outlook)', advice: 'Bu tür adresler kesin doğrulanamaz; kredi harcanmadı. Adresi güvenilir bir kaynaktan aldıysan gönderebilirsin.' },
  unknown: { label: '❔ Bilinmiyor', advice: 'Karşı sunucu cevap vermedi; birkaç gün sonra tekrar dene.' },
  invalid: { label: '❌ Geçersiz', advice: 'Gönderme: mail geri döner (bounce).' },
  no_mx: { label: '❌ Domain mail almıyor', advice: 'Bu domainde mail sunucusu yok (yazım hatası ya da kapanmış). Gönderme.' },
  disposable: { label: '❌ Tek kullanımlık / tuzak adres', advice: 'Gönderme.' },
  syntax: { label: '❌ Hatalı yazım', advice: 'Adresin yazımını kontrol et.' },
};

// Reoon "status" -> bizim sonuç
const REOON_MAP = {
  safe: 'valid', valid: 'valid',
  invalid: 'invalid', disabled: 'invalid',
  disposable: 'disposable', spamtrap: 'disposable',
  catch_all: 'accept_all', role_account: 'role',
  inbox_full: 'inbox_full', unknown: 'unknown',
};

// ------------------------------------------------------------------ menü
function onOpen() {
  SpreadsheetApp.getUi()
    .createMenu('✉️ E-posta Doğrulama')
    .addItem('Seçili hücreleri doğrula', 'verifySelection')
    .addItem('Adres Bul sekmesini çalıştır (Hunter)', 'findAddresses')
    .addItem('Kalan kredilerimi göster', 'showCredits')
    .addSeparator()
    .addItem('Reoon API anahtarını ayarla', 'setReoonKey')
    .addItem('Hunter API anahtarını ayarla', 'setApiKey')
    .addToUi();
}

function setApiKey() { askKey_('HUNTER_API_KEY', 'Hunter API anahtarı', 'hunter.io > API sayfasındaki anahtarı yapıştır:'); }
function setReoonKey() { askKey_('REOON_API_KEY', 'Reoon API anahtarı', 'reoon.com > Email Verifier > API sayfasındaki anahtarı yapıştır:'); }

function askKey_(prop, title, text) {
  const ui = SpreadsheetApp.getUi();
  const r = ui.prompt(title, text, ui.ButtonSet.OK_CANCEL);
  if (r.getSelectedButton() !== ui.Button.OK) return;
  const key = r.getResponseText().trim();
  if (!key) return;
  PropertiesService.getUserProperties().setProperty(prop, key);
  ui.alert('Kaydedildi. Anahtar sadece senin Google hesabında saklanır; tabloda görünmez.');
}

function getKeys_() {
  const p = PropertiesService.getUserProperties();
  return { reoon: p.getProperty('REOON_API_KEY') || '', hunter: p.getProperty('HUNTER_API_KEY') || '' };
}

// ------------------------------------------------------------------ doğrulama
function verifySelection() {
  const ui = SpreadsheetApp.getUi();
  const keys = getKeys_();
  if (!keys.reoon && !keys.hunter) {
    ui.alert('Önce menüden Reoon ve/veya Hunter API anahtarını ayarla.');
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
  const state = { reoonOff: !keys.reoon, hunterOff: !keys.hunter, notes: [] };
  const used = { cache: 0, free: 0, reoon: 0, hunter: 0 };
  let paidCalls = 0;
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
      used.cache++;
      continue;
    }

    const free = freeCheck_(email);
    if (free) {
      results[email] = { status: free, score: '', date: now };
      used.free++;
      log.sheet.appendRow([email, labelOf_(free), free, '', now, sheet.getName(), range.getCell(cell.r, cell.c).getA1Notation(), 'ücretsiz kontrol']);
      continue;
    }

    if (paidCalls >= MAX_PER_RUN) {
      stopReason = 'Bir seferde en fazla ' + MAX_PER_RUN + ' adres servise sorulur. Kalanlar için aynı seçimle tekrar çalıştır; doğrulananlar atlanır.';
      break;
    }
    const v = verifyPaid_(email, keys, state);
    if (!v) {
      stopReason = 'Doğrulama servislerinin ikisi de kullanılamıyor:\n' + state.notes.join('\n');
      break;
    }
    paidCalls++;
    used[v.source]++;
    results[email] = { status: v.status, score: v.score, date: now };
    log.sheet.appendRow([email, labelOf_(v.status), v.status, v.score, now, sheet.getName(), range.getCell(cell.r, cell.c).getA1Notation(), v.source]);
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
      (r.score !== '' && r.score !== undefined && r.score !== null ? 'Skor: ' + r.score + '/100\n' : '') +
      info.advice + '\n' +
      'Kontrol: ' + formatDate_(r.date)
    );
  });

  const lines = Object.keys(counts).map(function (k) { return k + ': ' + counts[k]; });
  const extra = state.notes.length && !stopReason ? '\n\nNot: ' + state.notes.join('\n') : '';
  ui.alert(
    'Doğrulama sonucu',
    lines.join('\n') +
      '\n\nKullanılan: Reoon ' + used.reoon + ' · Hunter ' + used.hunter +
      '\nKredisiz: ücretsiz kontrol ' + used.free + ' · daha önce doğrulanmış ' + used.cache +
      (stopReason ? '\n\n' + stopReason : '') + extra +
      '\n\nAyrıntılar hücre notlarında ve "' + LOG_SHEET_NAME + '" sekmesinde.',
    ui.ButtonSet.OK
  );
}

// Kredi harcamayan kontroller. Sonuç varsa durum kodunu, yoksa null döner.
function freeCheck_(email) {
  const domain = email.split('@')[1];
  if (SKIP_WEBMAIL && WEBMAIL.indexOf(domain) !== -1) return 'webmail';
  const mx = hasMailServer_(domain);
  if (mx === false) return 'no_mx';
  return null; // true ya da DNS cevap vermedi (null): servise sor
}

// true: mail alır, false: almaz, null: bilinmiyor (DNS hatası)
const MX_MEMO_ = {};
function hasMailServer_(domain) {
  if (Object.prototype.hasOwnProperty.call(MX_MEMO_, domain)) return MX_MEMO_[domain];
  MX_MEMO_[domain] = lookupMx_(domain);
  return MX_MEMO_[domain];
}

function lookupMx_(domain) {
  try {
    const ask = function (type) {
      const res = UrlFetchApp.fetch(DOH_URL + '?name=' + encodeURIComponent(domain) + '&type=' + type, { muteHttpExceptions: true });
      if (res.getResponseCode() !== 200) return null;
      return JSON.parse(res.getContentText());
    };
    const mx = ask('MX');
    if (!mx) return null;
    if (mx.Status === 3) return false; // NXDOMAIN: domain yok
    if (mx.Status !== 0) return null;
    if ((mx.Answer || []).some(function (a) { return a.type === 15; })) return true;
    const a = ask('A'); // MX yoksa A kaydı olan domain de mail alabilir (RFC 5321)
    if (!a || a.Status !== 0) return null;
    return (a.Answer || []).some(function (x) { return x.type === 1; });
  } catch (e) {
    return null;
  }
}

// Reoon -> Hunter. Sonuç {status, score, source} ya da ikisi de kullanılamıyorsa null.
function verifyPaid_(email, keys, state) {
  if (!state.reoonOff) {
    try {
      return reoonVerify_(keys.reoon, email);
    } catch (e) {
      state.reoonOff = true; // bu çalıştırmada Reoon'u bir daha deneme
      state.notes.push('Reoon: ' + e.message);
    }
  }
  if (!state.hunterOff) {
    try {
      return hunterVerify_(keys.hunter, email);
    } catch (e) {
      state.hunterOff = true;
      state.notes.push('Hunter: ' + e.message);
    }
  }
  return null;
}

function reoonVerify_(key, email) {
  const url = REOON_BASE + '/verify?email=' + encodeURIComponent(email) + '&key=' + encodeURIComponent(key) + '&mode=power';
  for (let attempt = 0; attempt < 3; attempt++) {
    const res = UrlFetchApp.fetch(url, { muteHttpExceptions: true });
    const code = res.getResponseCode();
    const text = res.getContentText();
    if (code === 429) {
      Utilities.sleep(2000 * (attempt + 1));
      continue;
    }
    let body = null;
    try { body = JSON.parse(text); } catch (e) { body = null; }
    const status = body && String(body.status || '').toLowerCase();
    if (code >= 400 || !body || status === 'error' || !REOON_MAP[status]) {
      const reason = (body && (body.reason || body.message || body.error)) || text.slice(0, 200);
      throw new Error('beklenmeyen yanıt (' + code + '): ' + reason);
    }
    const score = body.overall_score !== undefined ? body.overall_score : (body.score !== undefined ? body.score : '');
    return { status: REOON_MAP[status], score: score, source: 'reoon' };
  }
  throw new Error('çok fazla istek; birkaç dakika sonra tekrar dene');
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
    if (code === 429) {
      Utilities.sleep(2000 * (attempt + 1));
      continue;
    }
    let body = {};
    try { body = JSON.parse(res.getContentText()); } catch (e) { body = {}; }
    if (code === 401) throw new Error('API anahtarı geçersiz; menüden yeniden gir.');
    if (code === 402 || code === 403) throw new Error('kredin bitmiş ya da hesap kısıtlı (' + errText_(body) + ')');
    if (code >= 400) throw new Error('hata (' + code + '): ' + errText_(body));
    const d = body.data || {};
    const st = String(d.status || 'unknown').toLowerCase();
    return { status: RESULTS[st] ? st : 'unknown', score: d.score === undefined || d.score === null ? '' : d.score, source: 'hunter' };
  }
  throw new Error('şu an cevap vermiyor; birkaç dakika sonra tekrar dene.');
}

function showCredits() {
  const ui = SpreadsheetApp.getUi();
  const keys = getKeys_();
  const lines = [];
  if (keys.reoon) {
    try {
      const res = UrlFetchApp.fetch(REOON_BASE + '/check-account-balance/?key=' + encodeURIComponent(keys.reoon), { muteHttpExceptions: true });
      const b = JSON.parse(res.getContentText());
      const daily = b.remaining_daily_credits;
      const instant = b.remaining_instant_credits;
      lines.push(daily !== undefined || instant !== undefined
        ? 'Reoon: bugün kalan günlük kredi ' + daily + ' · kalıcı kredi ' + instant
        : 'Reoon: ' + res.getContentText().slice(0, 200));
    } catch (e) {
      lines.push('Reoon: bilgi alınamadı (' + e.message + ')');
    }
  } else {
    lines.push('Reoon: anahtar girilmemiş');
  }
  if (keys.hunter) {
    try {
      const res = UrlFetchApp.fetch(HUNTER_BASE + '/account?api_key=' + encodeURIComponent(keys.hunter), { muteHttpExceptions: true });
      const d = (JSON.parse(res.getContentText()).data) || {};
      const v = (d.requests && d.requests.verifications) || {};
      const sr = (d.requests && d.requests.searches) || {};
      lines.push('Hunter: bu ay ' + v.used + ' / ' + v.available + ' doğrulama, ' + sr.used + ' / ' + sr.available + ' adres bulma kullanıldı' + (d.reset_date ? ' (yenilenme: ' + d.reset_date + ')' : ''));
    } catch (e) {
      lines.push('Hunter: bilgi alınamadı (' + e.message + ')');
    }
  } else {
    lines.push('Hunter: anahtar girilmemiş');
  }
  ui.alert('Kalan krediler', lines.join('\n'), ui.ButtonSet.OK);
}

// ------------------------------------------------------------------ adres bulma (Hunter Email Finder)
const FINDER_SHEET_NAME = 'Adres Bul';
const FINDER_HEADERS = ['Ad Soyad', 'Şirket / Web sitesi', 'E-posta', 'Güven', 'Kaynak', 'Durum', 'Tarih'];
const FINDER_MAX_PER_RUN = 15;
const FINDER_MIN_SCORE = 70;
const TITLES = ['prof.', 'prof', 'dr.', 'dr', 'doç.', 'doc.', 'doç', 'assoc.', 'asst.', 'yrd.', 'öğr.', 'gör.', 'uzm.', 'av.', 'mr.', 'mrs.', 'ms.', 'sir'];

function findAddresses() {
  const ui = SpreadsheetApp.getUi();
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sheet = ss.getSheetByName(FINDER_SHEET_NAME);
  if (!sheet) {
    sheet = ss.insertSheet(FINDER_SHEET_NAME, ss.getSheets().length);
    sheet.getRange(1, 1, 1, FINDER_HEADERS.length).setValues([FINDER_HEADERS]).setFontWeight('bold');
    sheet.setFrozenRows(1);
    ui.alert('"' + FINDER_SHEET_NAME + '" sekmesi oluşturuldu.\n\nA sütununa ad soyad, B sütununa şirket adı ya da web sitesi yaz (ör. fortelabs.com), sonra bu menüyü tekrar çalıştır.\nE-posta sütunu dolu satırlar atlanır.');
    return;
  }
  const key = getKeys_().hunter;
  if (!key) {
    ui.alert('Adres bulmak için önce menüden "Hunter API anahtarını ayarla"yı seç.');
    return;
  }
  const last = sheet.getLastRow();
  if (last < 2) {
    ui.alert('"' + FINDER_SHEET_NAME + '" sekmesinde satır yok. A: ad soyad, B: şirket / web sitesi.');
    return;
  }
  const rows = sheet.getRange(2, 1, last - 1, FINDER_HEADERS.length).getValues();
  let done = 0, found = 0, notFound = 0, skipped = 0;
  let stopReason = '';
  for (let i = 0; i < rows.length; i++) {
    const row = rows[i];
    const name = String(row[0] || '').trim();
    const org = String(row[1] || '').trim();
    if (!name || !org || String(row[2] || '').trim() || String(row[5] || '').trim()) { skipped++; continue; }
    if (done >= FINDER_MAX_PER_RUN) {
      stopReason = 'Bir seferde en fazla ' + FINDER_MAX_PER_RUN + ' kişi aranır; kalanlar için tekrar çalıştır.';
      break;
    }
    let r;
    try {
      r = hunterFind_(key, name, org);
    } catch (e) {
      stopReason = 'Hunter: ' + e.message;
      break;
    }
    done++;
    const out = row.slice();
    out[6] = new Date();
    if (r.email) {
      found++;
      out[2] = r.email;
      out[3] = r.score;
      out[4] = r.source || 'Hunter (tahmin)';
      out[5] = r.score >= FINDER_MIN_SCORE ? 'Bulundu (Hunter)' : 'Düşük güven: göndermeden doğrula';
    } else {
      notFound++;
      out[5] = 'Bulunamadı (Hunter)';
    }
    sheet.getRange(i + 2, 1, 1, FINDER_HEADERS.length).setValues([out]);
  }
  ui.alert('Adres bulma sonucu',
    'Bulunan: ' + found + ' · Bulunamayan: ' + notFound + ' · Atlanan (dolu ya da daha önce aranmış): ' + skipped +
    (stopReason ? '\n\n' + stopReason : '') +
    '\n\nGöndermeden önce E-posta sütununu seçip "Seçili hücreleri doğrula"yı çalıştır.' +
    '\nBir satırı yeniden aratmak için Durum hücresini boşalt.',
    ui.ButtonSet.OK);
}

// "Prof. Dr. Cem Say" -> {first: 'Cem', last: 'Say'}
function splitName_(full) {
  const parts = String(full).replace(/\(.*?\)/g, ' ').split(/\s+/).filter(function (w) {
    return w && TITLES.indexOf(w.toLowerCase()) === -1;
  });
  if (!parts.length) return { first: '', last: '' };
  return { first: parts[0], last: parts.length > 1 ? parts[parts.length - 1] : '' };
}

// "https://www.FORTELABS.com/about" -> "fortelabs.com"; şirket adıysa boş döner
function asDomain_(org) {
  const v = String(org).trim().toLowerCase().replace(/^https?:\/\//, '').replace(/^www\./, '').split('/')[0];
  return /^[a-z0-9-]+(\.[a-z0-9-]+)+$/.test(v) ? v : '';
}

function hunterFind_(key, fullName, org) {
  const n = splitName_(fullName);
  const domain = asDomain_(org);
  let url = HUNTER_BASE + '/email-finder?api_key=' + encodeURIComponent(key) +
    (domain ? '&domain=' + encodeURIComponent(domain) : '&company=' + encodeURIComponent(org));
  url += n.last ? '&first_name=' + encodeURIComponent(n.first) + '&last_name=' + encodeURIComponent(n.last)
                : '&full_name=' + encodeURIComponent(fullName);
  for (let attempt = 0; attempt < 4; attempt++) {
    const res = UrlFetchApp.fetch(url, { muteHttpExceptions: true });
    const code = res.getResponseCode();
    if (code === 429 || code === 202) {
      Utilities.sleep(2000 * (attempt + 1));
      continue;
    }
    let body = {};
    try { body = JSON.parse(res.getContentText()); } catch (e) { body = {}; }
    if (code === 401) throw new Error('API anahtarı geçersiz; menüden yeniden gir.');
    if (code === 402 || code === 403) throw new Error('arama kredin bitmiş ya da hesap kısıtlı (' + errText_(body) + ')');
    if (code === 404 || code === 400 || code === 451) return { email: '', score: '' }; // kişi/şirket bulunamadı
    if (code >= 400) throw new Error('hata (' + code + '): ' + errText_(body));
    const d = body.data || {};
    const src = (d.sources || [])[0];
    return { email: d.email || '', score: d.score || 0, source: src ? (src.uri || src.domain || '') : '' };
  }
  throw new Error('şu an cevap vermiyor; birkaç dakika sonra tekrar dene.');
}

// ------------------------------------------------------------------ kayıt sekmesi
function openLog_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sheet = ss.getSheetByName(LOG_SHEET_NAME);
  if (!sheet) {
    sheet = ss.insertSheet(LOG_SHEET_NAME, ss.getSheets().length);
    sheet.appendRow(LOG_HEADERS);
    sheet.getRange(1, 1, 1, LOG_HEADERS.length).setFontWeight('bold');
    sheet.setFrozenRows(1);
  } else if (sheet.getLastColumn() < LOG_HEADERS.length) {
    // eski sürümün sekmesi: başlıkları tamamla
    sheet.getRange(1, 1, 1, LOG_HEADERS.length).setValues([LOG_HEADERS]).setFontWeight('bold');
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
