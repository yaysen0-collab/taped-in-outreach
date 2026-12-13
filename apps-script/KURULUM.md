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

## Adres bulma (Adres Bul sekmesi)
1. Menüden **Adres Bul sekmesini çalıştır (Hunter)**: ilk seferde **Adres Bul** sekmesi oluşur.
2. **A:** ad soyad (unvanlar sorun değil: "Prof. Dr. Cem Say"), **B:** şirket adı ya da web sitesi (ör. `fortelabs.com`; web sitesi daha isabetli).
3. Menüyü tekrar çalıştır: **E-posta** sütunu boş satırlar Hunter ile doldurulur (Güven, Kaynak, Durum).
   - Güven 70'in altındaysa Durum "Düşük güven: göndermeden doğrula" olur.
   - "Bulunamadı" satırları tekrar aranmaz (kredi harcamaz). Yeniden aratmak için Durum hücresini boşalt.
4. Göndermeden önce **E-posta** sütununu seç > **Seçili hücreleri doğrula**.

Hunter ücretsiz planda ayda 50 adres bulma hakkı var; bir seferde en fazla 15 kişi aranır.
Claude'un webde bulduğu adresleri de bu sekmeye yapıştırabilirsin (A: ad soyad, B: site, C: e-posta, E: kaynak linki).
