# E-posta doğrulama menüsü (Google Sheets + Reoon + Hunter)

Tablonun içinde çalışır; sunucu, GitHub ya da bulut gerektirmez ve **hiç e-posta göndermez**.

## Krediler nasıl harcanır
1. **Ücretsiz (kredi yok):** yazım hatası, Gmail/Outlook gibi webmail adresleri (zaten kesin doğrulanamaz),
   domain'in mail alıp almadığı. Ölü domainler servise hiç sorulmaz.
2. **Reoon:** günlük ücretsiz krediler önce kullanılır.
3. **Hunter:** Reoon'un kredisi bitince ya da anahtarı yoksa devreye girer (aylık ücretsiz krediler).
4. Son 90 günde doğrulanan bir adres tekrar sorgulanmaz.

## Kurulum (bir kerelik)
1. Google Sheet > **Uzantılar** > **Apps Script**.
2. Editördeki kodun hepsini sil, `EpostaDogrulama.gs` dosyasının tamamını yapıştır, **💾 Kaydet**.
3. Tabloyu yenile (F5). Üst menüde **✉️ E-posta Doğrulama** çıkar.
4. **reoon.com** adresinde ücretsiz kayıt ol > Email Verifier > **API** bölümünden anahtar oluştur.
   Menüden **Reoon API anahtarını ayarla** ile yapıştır.
5. Hunter anahtarı da girilmemişse **Hunter API anahtarını ayarla** ile ekle (yedek olarak).
6. İlk seferde Google "bu uygulamayı doğrulamadı" der: **Gelişmiş** > **(güvenli değil) sayfasına git** > **İzin ver**.

## Kullanım
E-posta hücrelerini seç > **✉️ E-posta Doğrulama > Seçili hücreleri doğrula**.
Sonuç hücre notunda (köşedeki üçgen) ve **Doğrulama Kayıtları** sekmesinde:
✅ Geçerli · ⚠️ Genel adres / Riskli / Webmail / Kutu dolu · ❔ Bilinmiyor · ❌ Geçersiz / Domain mail almıyor / Hatalı yazım.

**Kalan kredilerimi göster** iki servisin kalan kredisini gösterir.
