# E-posta doğrulama menüsü (Google Sheets + Hunter.io)

Hiçbir sunucu, GitHub ya da bulut gerektirmez; tablonun içinde çalışır ve **hiç e-posta göndermez**.

## Kurulum (bir kerelik, 3 dk)
1. Google Sheet'i aç > **Uzantılar** > **Apps Script**.
2. Açılan editörde `Kod.gs` (veya `Code.gs`) içindeki her şeyi sil, `EpostaDogrulama.gs` dosyasının tamamını yapıştır, **💾 Kaydet**.
3. Apps Script sekmesini kapat, tabloyu **yenile** (F5). Üst menüde **✉️ E-posta Doğrulama** çıkar.
4. **✉️ E-posta Doğrulama > Hunter API anahtarını ayarla** > anahtarı yapıştır.
   - İlk seferde Google izin ister: **Devam** > hesabını seç > "Google bu uygulamayı doğrulamadı" ekranında
     **Gelişmiş** > **(güvenli değil) sayfasına git** > **İzin ver**. Bu, kendi yazdığın betik için normaldir;
     betik sadece bu tabloya ve Hunter'a erişir (`@OnlyCurrentDoc`).

## Kullanım
1. E-posta hücrelerini seç (bir sütun, birkaç hücre, hangi sekmede olursa).
2. **✉️ E-posta Doğrulama > Seçili hücreleri doğrula**.
3. Sonuç her hücrenin **notunda** (hücrenin köşesindeki küçük üçgen, üzerine gel):
   - ✅ **Geçerli**: gönderebilirsin
   - ⚠️ **Riskli (catch-all) / Webmail**: adres var olabilir ama kesin değil
   - ❔ **Bilinmiyor**: birkaç gün sonra tekrar dene
   - ❌ **Geçersiz / Hatalı yazım / Tek kullanımlık**: gönderme
4. Tüm sonuçlar **Doğrulama Kayıtları** sekmesinde birikir. Son 90 günde doğrulanan adres tekrar sorgulanmaz.

Hunter ücretsiz planda ayda 100 doğrulama var; **Hunter kredimi göster** ile kalanı görebilirsin.
Bir seferde en fazla 25 yeni adres doğrulanır; fazlası için aynı seçimle tekrar çalıştır.
