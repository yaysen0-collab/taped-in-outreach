# Kurulum (adım adım)

## 0. Yerelde çalıştır
```bash
cd taped-in-outreach
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env          # sonra .env'i doldur (aşağıda)
cp data/contacts.sample.csv data/contacts.csv
python -m outreach doctor
python -m outreach preview
python -m outreach run --dry-run --now 2026-12-14T14:50Z   # NY 09:50 gibi davranır
```

## 1. Gönderici posta kutusu (Google Workspace)
- Gerçek bir kişinin kutusunu kullan (ör. `ad@modagir.app`). `noreply@` gibi bir adres kullanma.
- Google Hesabı > Güvenlik > 2 Adımlı Doğrulama açık olmalı. Ardından **Uygulama şifreleri** bölümünden 16 haneli bir şifre üret ve `.env` içindeki `SMTP_PASSWORD` alanına yaz.
  (Workspace yöneticisi uygulama şifrelerini kapattıysa Admin > Security bölümünden açman gerekir.)
- IMAP'i aç: Gmail > Ayarlar > Yönlendirme ve POP/IMAP > IMAP etkin. Yanıt ve bounce tespiti buna bağlı.

## 2. DNS (modagir.app domain panelinde)
| Kayıt | Host | Değer |
|---|---|---|
| TXT (SPF) | `@` | `v=spf1 include:_spf.google.com ~all` (Tek SPF kaydı olmalı. Başka servisler de mail atıyorsa onların `include:` ifadesini aynı kayda ekle.) |
| TXT (DKIM) | `google._domainkey` | Google Admin > Apps > Gmail > Authenticate email > *Generate new record* (2048-bit). Kaydı ekledikten sonra panelde **Start authentication** butonuna bas. |
| TXT (DMARC) | `_dmarc` | Başlangıç: `v=DMARC1; p=none; rua=mailto:ad@modagir.app; adkim=r; aspf=r`. 2–4 temiz hafta sonra `p=quarantine` yap. |

DNS ayarlandıktan sonra `python -m outreach doctor` komutunda SPF, DKIM ve DMARC satırlarının hepsi PASS olmalı. `run --live`, bu satırlardan biri FAIL iken **mail göndermeyi reddeder**.

## 3. Hunter.io
hunter.io > API sekmesinden anahtarı kopyala ve `.env` içindeki `HUNTER_API_KEY` alanına yaz. Krediyi kontrol etmek için:
```bash
python -m outreach verify               # önizleme, kredi harcamaz
python -m outreach verify --live --limit 3
```

## 4. Google Sheet bağlantısı (servis hesabı)
1. console.cloud.google.com adresinde bir proje seç (Firebase projen de olur), **Google Sheets API**'yi etkinleştir.
2. IAM > Service Accounts > Create. Ardından Keys > Add key > JSON. İnen dosyayı projede `service-account.json` olarak sakla (`.gitignore` bunu dışarıda bırakıyor).
3. Sheet'i servis hesabının e-postasıyla (`...@...iam.gserviceaccount.com`) **Editor** olarak paylaş.
4. `.env` dosyasında şunları ayarla: `STORE_BACKEND=sheets`, `GOOGLE_SERVICE_ACCOUNT_FILE=service-account.json`, `SHEET_TAB=Outreach` (kod bu sekmeyi kendisi açar; tasarımlı "Lider Takip" sekmesine dokunmaz).
5. `python -m outreach doctor` komutu eksik sütunları sekmenin **sonuna** ekler.

## 5. İlk gerçek test (sadece sana gider)
```bash
python -m outreach test-send --live --to senin@gmail.com
```
Gmail'de maili aç, ⋮ menüsünden **Orijinali göster**'e tıkla. SPF, DKIM ve DMARC'ın üçü de **PASS** olmalı. İstersen mail-tester.com ile de bir puan al.

## 6. Canlıya geçiş
1. `.env` içinde `TEST_RECIPIENT=senin@adresin` ayarla, `DRY_RUN=false` yap ve `run --live` çalıştır. Bu turda gerçek kişilere değil sana gider (Sheet'te `last_error` sütununa `TEST:` notu düşer). Test satırlarını sonra elle `verified` durumuna geri al.
2. `TEST_RECIPIENT` alanını boşalt ve `WARMUP_START_DATE=<bugün>` ayarla. İlk haftalarda günlük limit 5 → 8 → 12 → 15 olarak artar.

## 7. Otomatik çalıştırma (GitHub Actions, public repo = ücretsiz)
Repo **public** olduğu için Actions ücretsiz. Kod, tablo ID'si ve şifreler repoda **yok**; hepsi GitHub'ın Secrets/Variables bölümünde duruyor. Bunlar public repolarda da gizli kalır.

- **Secrets** (loglarda `***` görünür): `SMTP_PASSWORD`, `HUNTER_API_KEY`, `GOOGLE_SERVICE_ACCOUNT_JSON_B64`, `SHEET_ID`, `FROM_EMAIL`, `SMTP_USER`; isteğe bağlı olarak `TEST_RECIPIENT` ve `REPLY_TO`
- **Variables** (loglarda **açık** görünür, içlerine kimlik bilgisi koyma): `SHEET_TAB` (`Outreach`), `FROM_NAME`, `WARMUP_START_DATE`, `MAX_PER_DAY`. Hazır olunca `DRY_RUN=false` ekle.

Public repolarda **Actions logları herkese açıktır**. Bu yüzden workflow `REDACT_OUTPUT=true` ile çalışır: loglarda kişi adı, mail adresi ve mail içeriği görünmez (ör. `m***@l***.com`, `row 5`). Ayrıntıları görmek için Google Sheet'teki `status` ve `last_error` sütunlarına bak.

Not: GitHub, 60 gün boyunca hiç commit gelmeyen public repolarda zamanlanmış çalıştırmaları otomatik durdurur. Durursa Actions sayfasından tekrar açman yeterli.

### Alternatif: Google Cloud (faturalandırma gerektirir)
`deploy/gcp_deploy.sh` ve `deploy/ctl.sh` ile aynı sistem Cloud Run + Cloud Scheduler üzerinde de çalışır. Bunun için projede faturalandırmanın açık olması gerekir. Önce `deploy/env.yaml` dosyasını kendi değerlerinle doldur, sonra Cloud Shell'de `bash deploy/gcp_deploy.sh` komutunu çalıştır.
