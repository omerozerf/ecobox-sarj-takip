# ecobox-sarj-takip

Ecobox AC şarj prizlerinin durumunu gece gündüz kaydeden küçük bir Python servisi ve üstünde
çalışan bir Telegram botu ile bir Slack botu. Bot Hacettepe Teknokent'i gösterir; kayıt bütün
Ecobox sitelerini kapsar.

- **Veri havuzu:** her 3 dakikada bir tüm Ecobox prizlerinin durumu SQLite'a yazılır (tek durum
  isteği zaten hepsini getirir). Bot komutları ve bildirimler yalnızca görünen kapsamı
  (`ECOBOX_SCOPE`, varsayılan Hacettepe) gösterir; diğer siteler karşılaştırma için tutulur.
- **Analiz:** biriken geçmiş, yüksek sesle söylenebilecek cümlelere çevrilir: hangi saatte boş
  priz bulmak kolay, insanlar ne zaman takıp çıkarıyor, bir araç prizde ne kadar kalıyor,
  hangi priz yürümeye değer, hangisi arızalı, Hacettepe diğer sitelere göre ne kadar yoğun, bu
  hafta geçen haftadan farklı mı. Her bulgu neye dayandığını yazar; verisi yetmeyen bulgu tahmin
  etmez, neye ihtiyacı olduğunu tek satırda söyler.
- **Grafikler:** telefonda okunur PNG'ler (gün × saat ısı haritası, takma/çıkarma saatleri,
  priz zaman çizelgesi, prizde kalma süresi, site karşılaştırması); başlıkları çıkarımı söyler.
- **Telegram ve Slack botu:** anlık durum, "boşalınca haber ver", istatistik, analiz,
  grafik, haftalık özet ve şarj süresi/ücret tahmini. İkisi aynı komutları bilir; biri, ikisi
  ya da hiçbiri açık olabilir.

Kaydedici ve metin komutları yalnızca Python standart kütüphanesini kullanır (Python 3.14).
Grafikler için matplotlib gerekir; proje içindeki `.venv`'e kurulur. matplotlib yoksa her şey
çalışmaya devam eder, yalnızca grafik istenince bunu söyleyen bir cevap gelir. Telegram ya da
Slack token'ı olmadan da kaydedici çalışır; veri toplamaya bot hazır olmadan başlanabilir.

**Süre adı:** API bir prizin "dolu" olduğunu söyler ama araç hâlâ şarj mı oluyor, yoksa şarjı
bitip takılı mı duruyor ayırt etmez; enerji ya da araç bilgisi de vermez. Bu yüzden bir aracın
süresi her yerde **prizde kalma süresi** diye geçer, şarj süresi değil.

**Kısa kesintiler:** API bir prizi ara sıra bir iki ölçümlük offline ya da arızalı gösterir; araç
bu sırada prizde kalır. Öncesi ve sonrası aynı durumda olan, iki ucu da boşluksuz gözlenmiş ve en
fazla `ECOBOX_BLIP_MAX_S` (varsayılan 12 dk) süren böyle bir kayıt analizde yok sayılır: prizde
kalmayı ikiye bölmez, dönüş yeni takma sayılmaz (`ecobox/blips.py`). Veritabanındaki geçişler
olduğu gibi kalır.

## Başlangıç

```bash
cd ecobox-sarj-takip
cp .env.example .env            # gerekirse düzenleyin
scripts/setup_venv.sh           # .venv + matplotlib (grafikler için; isteğe bağlı)
python3 -m ecobox --help
python3 -m ecobox poll-once     # ilk canlı kontrol: listeyi ve durumu bir kez çeker, yazdırır
python3 -m ecobox run           # sürekli çalıştır (Ctrl+C ile durur)
```

Diğer komutlar (ağ isteği yapmaz, yalnızca veritabanını okur):

```bash
python3 -m ecobox status                    # son kaydedilen durum
python3 -m ecobox status --location ego     # yalnızca bir konum
python3 -m ecobox stats                     # görünen kapsam (Hacettepe)
python3 -m ecobox stats --location ego      # konum filtresi (ör. ego, "f blok", arge)
python3 -m ecobox estimate 20 80            # %20 → %80 süre, bitiş saati, ücret
python3 -m ecobox insights                  # botun `analiz` cevabı
python3 -m ecobox insights --location ego   # konum; kapsam dışı bir site de olabilir
.venv/bin/python -m ecobox charts --out /tmp/grafikler            # bütün grafikler
.venv/bin/python -m ecobox charts --out /tmp/grafikler --kind saat
python3 -m ecobox poll-once --no-store      # veritabanına yazmadan bir kez çek
python3 -m ecobox import-snapshots          # GitHub görüntülerini Mac'in boşluklarına ekle
```

Testler ağa çıkmaz; fixture, sentetik geçmiş ve sahte istemcilerle çalışır:

```bash
.venv/bin/python -m unittest discover -s tests          # hepsi
/opt/homebrew/bin/python3 -m unittest discover -s tests # matplotlib'siz; çizim testleri atlanır
```

## Arka planda sürekli çalıştırma (launchd)

```bash
scripts/install_launchd.sh      # ~/Library/LaunchAgents/local.ecobox-sarj-takip.plist kurar ve başlatır
scripts/uninstall_launchd.sh    # durdurur ve kaldırır (veri ve loglar kalır)
```

Servis oturum açıldığında başlar ve çökerse yeniden başlatılır. Loglar `logs/` altında.
`.venv` varsa servis onun Python'uyla çalışır (grafikler için), yoksa
`/opt/homebrew/bin/python3` ile. `.venv`'i sonradan kurduysanız `install_launchd.sh`'ı yeniden
çalıştırın; servis kodu yalnızca açılışta yüklediği için kod değişiklikleri de yeniden
başlatınca devreye girer.
**API kesintisi:** bir ankette kayıtlı prizlerin en az %80'i birden offline görünürse (en az 40
priz kayıttayken) bu bir API kesintisidir (`ecobox/outage.py`). Anket olduğu gibi kaydedilir;
kısa bir kesinti analizde bir blip gibi ayıklanır. Kesinti boyunca bildirim gitmez; ilk normal
ankette her priz kesintiden önceki durumuyla kıyaslanır, böylece kesintiden önce de boş olan bir
priz için sahte "boşaldı" mesajı gitmez, kesinti sırasında gerçekten boşalan priz ise haber verilir.
Servis kesinti sırasında yeniden başlarsa bu karşılaştırma kaybolur.

Mac uyurken kayıt olmaz; bu boşluklar veritabanında işaretlenir ve zamanlama istatistiklerine
katılmaz (aşağıya bakın). Boşlukları GitHub'daki ikinci kaydedici doldurabilir (sonraki bölüm).

## Mac uyurken: GitHub görüntüleri

GitHub Actions'taki `collect` iş akışı (`.github/workflows/collect.yml`) 3 dakikada bir bütün
prizlerin ham durumunu çekip deponun `data` dalına `snapshots/` altına yazar (biçim:
`ecobox/snapshot.py`). Dal günde tek commit tutar: o günün her ölçümü aynı commit'i günceller
(amend + force-push), gün UTC'ye göre döner. GitHub'ın zamanlayıcısı bu depoda hiç tetiklenmediği için iş akışı ona
bağlı değildir: tek çalışma yaklaşık 5,5 saat döngüde kalır, biterken yerine yenisini başlatır.
Zincir koparsa `watchdog` iş akışı (saatte bir, zamanlayıcı çalışırsa) onu yeniden başlatır;
elle başlatmak için `gh workflow run collect.yml`, durdurmak için çalışan işi iptal edin.
Bu kaynak Mac'in yerini tutmaz, yalnızca boşluklarını doldurur.

Zincir durursa servis bunu içe aktarma sırasında fark eder: `data` dalındaki son kayıt
`ECOBOX_COLLECTOR_STALE_S` saniyeden (varsayılan 30 dk) eskiyse bota bir kez "GitHub toplayıcı
durmuş" uyarısı, kayıt yeniden akınca bir kez "yeniden çalışıyor" mesajı gider.

`.env`'de `ECOBOX_SNAPSHOT_REPO_URL` doluysa servis açılışta ve sonra saatte bir
(`ECOBOX_SNAPSHOT_IMPORT_S`) `data` dalını `data/remote` altına girişsiz https ile çeker (sistemin
`git`'i; ilk seferde sığ klon, sonra yalnızca yenileri) ve görüntüleri veritabanına ekler. Bu iş
kendi iş parçacığında çalışır; git ya da uzun bir geriye dönük ekleme kaydediciyi bekletmez.
Aynısı elle: `python3 -m ecobox import-snapshots` (ya da `--dir <klasör>` ile git'siz). Adres
boşsa özellik kapalıdır.

Kural: bir görüntü yalnızca Mac'in kendisinin görmediği bir ana aitse kullanılır. Mac'in başarılı
bir okuması görüntüye yarım aralıktan (varsayılan 90 sn) yakınsa ya da görüntü, aralarında boşluk
eşiğinden (7,5 dk) az olan iki Mac okumasının arasındaysa görüntü atlanır. Yani Mac uyanıkken
yalnızca Mac'in örnekleri kalır; iki kaynak birbirine karışmaz. Yarım aralık, bir boşluğun
kenarında Mac'in son okumasıyla ilk görüntü arasındaki adımı eşiğin altında tutar (90 + 300 sn
< 450 sn), yani doldurmanın kendisi kenarda yapay bir boşluk yaratmaz.

- Eklenen örnekler `poll_log`'da `kind='snapshot'` satırlarına bağlıdır (Mac'inkiler
  `kind='status'`); kapsam kaynağa göre ayrı raporlanır.
- Geçmişe örnek eklenince o prizin geçişleri ve boşlukları, eklenen ilk örnekten önceki örnekten
  eklenen son örnekten sonraki örneğe kadar kaydedicinin kendi kuralıyla yeniden hesaplanır
  (`ecobox/sequence.py`): sonuç, kaydedici birleşik diziyi sırayla görmüş gibidir. Görüntüler
  arasında da eşikten uzun ara varsa (GitHub bir işi atladıysa) boşluk yazılır ve geçiş
  `uncertain` işaretlenir.
- Bir görüntü en az boşluk eşiği kadar (7,5 dk) eskiyince alınır; daha yenisi bir sonraki
  çalıştırmaya kalır, çünkü Mac'in yanına düşecek bir okuması henüz gelebilir.
- İlerleme `service_state`'te (`snapshot_import_cursor`) tutulur; her çalıştırma yalnızca
  yenileri okur. Aynı görüntü iki kez eklenmez (ilerleme kaydı silinse bile).
- Yerel katalogda olmayan prizlerin satırları atlanır, kaydedicinin kayıt kapsamı dışındaki
  prizleri atlaması gibi; katalog boşsa hiçbir şey alınmaz ve görüntüler sonraya kalır.

## Telegram botunu kurma

1. Telegram'da **@BotFather**'a yazın, `/newbot` deyin, bir isim ve `_bot` ile biten bir
   kullanıcı adı verin. Size bir token verir.
2. Token'ı `.env` içine yazın: `TELEGRAM_BOT_TOKEN=123456:ABC...`
   `TELEGRAM_CHAT_ID` şimdilik boş kalsın.
3. Servisi başlatın (`python3 -m ecobox run` ya da launchd ile) ve bota herhangi bir mesaj atın.
   Bot size sohbetin chat id'sini söyler.
4. Bu sayıyı `.env` içine `TELEGRAM_CHAT_ID=...` olarak yazın ve servisi yeniden başlatın
   (launchd'de: `scripts/install_launchd.sh` yeniden çalıştırılabilir).

Bot yalnızca bu chat id'ye hizmet verir; başka sohbetlere "özel kullanım" der. Token loglara
yazılmaz.

Komutlar: `/durum [konum]`, `/haberver [konum]`, `/iptal`, `/istatistik [konum]`,
`/analiz [konum]`, `/grafik [tür] [konum]`, `/tahmin <şu anki %> [hedef %] [konum]` (hedef yoksa %80 ve %100), `/yardim`.
Bot açılınca bu komutları Telegram'ın "/" menüsüne de yazar (`setMyCommands`; olmazsa bot yine
çalışır). Komut yazmadan bir konum adı yazmak (`ego`, `f blok boş mu`) `durum <konum>` sayılır;
tanınmayan başka bir mesaja kısa bir "tanımıyorum" cevabı gelir. Bilinmeyen bir konuma cevap,
yazılabilecek kısa konum adlarını önerir (ör. `arge · ego · f blok · otopark`).

- `durum [konum]`: şu an hangi priz boş. Hiç boş priz yoksa ve geçmişte en az 3 gün bu saatte
  ölçülebildiyse "Bu saatte genelde … içinde biri boşalıyor" satırı eklenir.
- `istatistik [konum]`: şimdi gidersem boş bulur muyum. Önümüzdeki saatlerin boş priz şansı
  (kayıt olmayan saatler tek satırda), takma ve çıkarmanın en yoğun 2 saati (`analiz` ile aynı
  hesap ve eşik), prizde kalma süresi ve en sık boş prizler. Hepsi doluysa bekleme bilgisi başta.
- `analiz [konum]`: geçmiş: ne zaman boş, araçlar kaç saat kalıyor (aşağıda).

`/haberver` bir kez çalışır: eşleşen bir AC priz boş duruma geçince mesaj atar ve abonelik kapanır.
Bildirim kurulduğu konumu korur ("Tekrar haber için: /haberver ego").

## Slack botunu kurma

Bot, Slack'te yalnızca sizin ve botun bulunduğu özel bir kanalda çalışır. Herkese açık bir adres
ya da websocket gerekmez: servis birkaç saniyede bir kanalın geçmişini Slack Web API'den okur
(`conversations.history`) ve cevabı `chat.postMessage` ile yazar.

1. https://api.slack.com/apps adresinde **Create New App → From scratch** ile çalışma alanınıza
   bir uygulama açın.
2. **OAuth & Permissions → Bot Token Scopes** altına şu beş kapsamı ekleyin:
   `chat:write`, `groups:write`, `groups:read`, `groups:history` ve grafikleri yüklemek için
   `files:write`. Bot zaten kuruluysa `files:write`'ı ekleyip uygulamayı çalışma alanına
   yeniden kurun (**Reinstall to Workspace**); token değişmez. İzin yoksa bot grafiğin yerine
   bunu söyleyen bir mesaj yazar, diğer komutlar çalışmaya devam eder.
3. **Install to Workspace** deyin ve verilen **Bot User OAuth Token**'ı (`xoxb-...`) `.env` içine
   `SLACK_BOT_TOKEN=...` olarak yazın.
4. Kendi üye id'nizi bulun (Slack'te profiliniz → ⋮ → **Copy member ID**, `U...` ile başlar) ve
   `SLACK_USER_ID=...` olarak yazın. Kanal adı `SLACK_CHANNEL_NAME` (varsayılan `ecobox-sarj`).
5. Servisi yeniden başlatın. İlk açılışta bot özel kanalı kendisi açar, sizi davet eder ve
   yardım mesajını yazar. Elle bir şey yapmanız gerekmez.

Kanal id'si ve işlenen son mesajın zamanı veritabanında (`service_state` tablosu) tutulur;
yeniden başlatmada kanal tekrar açılmaz, eski mesajlara tekrar cevap verilmez. Kanal adı
Slack'te zaten kullanılıyorsa bot başka bir ad uydurmaz: logda bunu yazar ve yalnızca Slack
tarafı durur. `.env`'de kullanılmayan bir ad seçip servisi yeniden başlatın.

**Slack'te komutlar başına `/` koymadan yazılır**, çünkü Slack `/` ile başlayan her mesajı kendi
slash komutu sanıp yutar: `durum`, `haberver ego`, `haberver f blok`, `iptal`,
`istatistik f blok`, `analiz`, `grafik saat ego`, `tahmin 40`, `yardim` (ya da `yardım`). Büyük/küçük harf fark etmez;
başına `!` koyarsanız da çalışır. Kanalda yalnızca `SLACK_USER_ID`'nin yazdıkları cevaplanır.

Abonelikler yapıldıkları yere bağlıdır: Slack'te `haberver` derseniz bildirim Slack'e,
Telegram'da `/haberver` derseniz Telegram'a gelir; ikisi aynı anda açık olabilir. `iptal`
yalnızca yazıldığı taraftaki aboneliği kapatır.

Grafik istenince ayrı bir metin mesajı gelmez: resim, altında çıkarımı ve diğer grafik türleri
yazan kısa bir altyazıyla gider (Slack'te dosya başlığı ve dosyayla gelen yorum).

Slack'in hız sınırına takılırsa (HTTP 429) servis Slack'in söylediği süre kadar bekler. Slack ya
da Telegram tarafındaki bir hata kaydediciyi ve diğer botu durdurmaz. Token loglara yazılmaz.

## Analiz ve grafikler

`analiz [konum]` bulguları en kullanışlıdan başlayarak sıralar; her bulgunun altında `↳` ile
neye dayandığı yazar. Verisi yetmeyenler en altta tek bir `⏳` paragrafında, bekledikleri veriye
göre gruplanır ("5 araç dolunca (şu an 3): prizde kalma süreleri. 1 günlük kayıt dolunca: …").
Saat bulgusu 3 günden az kayıtta genel bir kalıp gibi değil "Şimdiye kadar (N gün)" diye yazılır.
Sözcükler sabittir: prizdeki bir kullanım "araç", olaylar "takma / çıkarma", veri kapsamı
"N saatlik/günlük kayıt".
Konum verilmezse görünen kapsam (Hacettepe) analiz edilir; görünen kapsamda eşleşmeyen bir
konum bütün kayıtlı sitelerde aranır. Analiz son 8 haftaya bakar, veri biriktikçe kendiliğinden
netleşir.

| Bulgu | Gerekli en az veri |
|---|---|
| Boş priz bulmanın en kolay/zor saati (hafta içi ve hafta sonu ayrı) | 3 saat diliminde 10'ar okuma (yarım saat) |
| Saat bulgusunun "hafta içi" kalıbı olarak yazılması | O gün grubunda 3 farklı tarih |
| İlk bakılacak priz / nadiren boş olanlar (zamanın %10'undan az) | Priz başına 60 okuma (3 saat) |
| Prizde kalma süresi | 5 araç (kayıt kesintisine denk gelmeyen) |
| Takma ve çıkarma saatleri | 5 kesin takma ya da çıkarma |
| Geliş saatine göre kalma süresi | 2 zaman diliminde 3'er araç |
| Priz başına günlük kullanım | Priz başına 1 günlük kayıt |
| 4 saatten uzun kalanlar | 5 araç |
| Arıza, çevrimdışı, bakım payı | Priz başına 60 okuma |
| Diğer Ecobox siteleriyle karşılaştırma | Ortak pencerede en az 3 başka site ve 1 günlük kayıt |
| Geçen haftaya göre değişim | Son iki haftanın her birinde 2,5 günlük kayıt |

Eşikler `ecobox/insights.py` içindeki `Thresholds`'ta; yeni bir bulgu türü bir kural
fonksiyonu yazıp `DEFAULT_RULES`'a eklenerek gelir.

`grafik [tür] [konum]` türleri: `harita` (varsayılan; gün × saat boş priz şansı; eski adı `isi`
de çalışır), `saat` (takma ve çıkarma saatleri), `zaman` (priz zaman çizelgesi, son 24 saat ve
son 7 gün; 7 günlük resim 1 gün kayıttan sonra gelir), `sure` (prizde kalma süresi), `site`
(sitelere göre AC doluluk; yalnızca en az 2 AC prizli siteler, sıralamada Hacettepe'nin 4 üstü
ve 4 altı, en altta diğer sitelerin ortalaması; `analiz` ile aynı eşikleri bekler). Grafik
başlığı çıkarımın kendisidir ("Hafta içi boş priz en kolay 07:00–08:00"); eşik dolmadıysa tarif
edici bir başlık kalır. Kayıt olmayan hücreler taralı çizilir, "%0"dan ayırt edilir; her grafik
alt başlığında kaç prize ve ne kadar kayda dayandığını yazar. Yazılar telefonda (≈360 px
genişlik) okunacak boyutta: hiçbiri 15 punto altında değil.

**Haftalık özet:** `DIGEST_WEEKDAY` ve `DIGEST_HOUR` (İstanbul saati) geldiğinde, son 7 günün
bulguları (önce haftalık değişim, en fazla 4 bulgu, "henüz erken" listesi olmadan) ve aynı 7
günün gün × saat grafiği açık olan her bota kendiliğinden gider. Mac o an uykudaysa aynı hafta
uyanınca gönderilir; haftada bir kereden fazla gitmez (gönderilen hafta `service_state`'te
tutulur). Toplam kayıt `DIGEST_MIN_DAYS` günden azsa gönderilmez. `DIGEST_WEEKDAY=0` kapatır.

## Web sitesi

Herkese açık sayfa: https://omerozerf.github.io/ecobox-sarj-takip/

`site/` altındaki statik dosyalar (derleme adımı, çerçeve ya da dış kaynak yok) GitHub Pages'e
`site` iş akışıyla yayınlanır. İki veri kaynağı vardır:

- **İstatistikler** tek bir `data.json`'dan gelir. `python -m ecobox site-data` onu `data`
  dalındaki görüntülerden ve Ecobox'ın istasyon listesinden üretir; `.env` ve veritabanı
  gerekmez. Sayılar botla aynı koddan (`Statistics`, `InsightEngine`) çıkar, sayfa hiçbirini
  kendi hesaplamaz. Dosyanın biçimi `ecobox/site_data.py` başındadır.
- **İki taraf.** Görünen kapsam ikiye ayrılır: `ECOBOX_PRIMARY_TERMS` (varsayılan
  `ego,f blok,dc`) kapsam içinde eşleşen prizler öne çıkan taraftır, kalanı (bugün Arge ve
  3. Arge Otopark) "diğer yerleşke" olarak daha soluk gösterilir. Her analiz iki taraf için ayrı
  hesaplanır (`data.json` içindeki `areas`). Değer boş bırakılırsa ayrım kapanır.
- **Şarjım ne zaman dolar?** Ziyaretçi şu anki yüzdesini yazar, sayfa %80 ve %100 için saati
  söyler. Süreler botun `tahmin` komutuyla aynı koddan (`ChargeEstimator`) gelir ve `data.json`
  içindeki `charge` tablosuna yazılır; tarayıcı yalnızca iki değeri çıkarıp şu ana ekler.
  Yüzde yazıldığı gibi kalır, saatler ise sayfa açıkken de yenilenince de hep şu ana göre
  hesaplanır. Yazılan yüzde yalnızca o cihazda (`localStorage`) 24 saat hatırlanır, hiçbir
  yere gönderilmez; alan silinince unutulur.
- **Canlı durum** tarayıcıda doğrudan `data` dalındaki günün dosyasından okunur ve üç dakikada
  bir yenilenir. GitHub'ın önbelleği yüzünden birkaç dakika gecikebilir; sayfa okumanın yaşını
  gösterir ve 15 dakikadan eskiyse "son bilinen durum" der.

`site` iş akışı `main`'e her push'ta ve elle (`gh workflow run site.yml`) çalışır; ayrıca
`collect` döngüsü onu yaklaşık saatte bir tetikler (toplayıcının push'ları iş akışı
başlatmaz). Yayın kopyasında CSS ve JS adreslerine commit kimliği eklenir (`stamp-site`): GitHub
Pages her dosyayı 10 dakika önbelleğe aldırdığı için, eklenmezse yayından hemen sonra yeni HTML
eski CSS ve JS ile açılabilir. Yerelde denemek için:

```bash
git archive origin/data snapshots | tar -x -C /tmp/ecobox-site
cp -R site/. /tmp/ecobox-site/
python -m ecobox site-data --snapshots /tmp/ecobox-site/snapshots --out /tmp/ecobox-site/data.json \
  --snapshot-base-url https://raw.githubusercontent.com/omerozerf/ecobox-sarj-takip/data/snapshots
python3 -m http.server --directory /tmp/ecobox-site 8000
```

## Veriler nerede

`data/ecobox.sqlite3` (git'e girmez). Tüm zamanlar UTC saklanır; saat/gün istatistikleri
İstanbul saatine göre hesaplanır.

| Tablo | İçerik |
|---|---|
| `poll_log` | Her istek (durum ve istasyon listesi), başarılı/hatalı, süre; GitHub'dan alınan görüntüler `kind='snapshot'`. Kapsama buradan görülür. |
| `charge_points`, `connectors` | Kaydedilen istasyonlar ve prizler (tip, güç, ham JSON, çalışma saati ve otomatik şarj bayrakları, son rezervasyon alanları). |
| `catalog_snapshots` | Her istasyon listesi yenilemesinde her prizin rezervasyon, bakım, çalışma saati ve erişim alanları; değişimleri geriye dönük görmek için. |
| `tariff_history` | Her prizin tarife geçmişi; fiyat değişince yeni satır. |
| `samples` | Her okumada her prizin normalize durumu ve ham alanları; API yeni bir alan göndermeye başlarsa `extra_json`'da saklanır. |
| `transitions` | Durum değişimleri; `uncertain=1` ise gerçek zaman bilinmiyor. |
| `gaps` | Kayıt boşlukları (önceki örnek 2,5 × aralıktan eski). |
| `subscriptions` | Bekleyen "haber ver" abonelikleri; `transport` (telegram/slack) hangi tarafta bildirileceğini söyler. |
| `service_state` | Kalıcı servis durumu: Slack kanal id'si, işlenen son Slack mesajının zamanı, GitHub görüntülerinde gelinen yer. |

Şema değişiklikleri servis açılırken kendiliğinden uygulanır; yalnızca ekleme yapar (eksik tablo
ve sütunları ekler), mevcut satırlara dokunmaz ve tekrar çalışınca bir şey değiştirmez.

Rezervasyon alanları (`connectorReservationStatus`, `nearByConnectorReservations`) durum
isteğinde değil istasyon listesinde geliyor; liste günde bir kez çekildiği için bu alanların
geçmişi günlük çözünürlüktedir.

**Disk:** bütün siteler kaydedilince veritabanı günde yaklaşık 18 MB büyür (168 priz × 480
okuma; sentetik bir günle ölçüldü), ayda ~0,5 GB. Yalnızca Hacettepe kaydetmek için
`ECOBOX_RECORD_SCOPE=hacettepe`.

**Boşluklar:** Bir prizin önceki örneği 2,5 × okuma aralığından (varsayılan 7,5 dk) eskiyse, o
arada olan değişimin zamanı bilinmez. Bu geçişler `uncertain` işaretlenir; takılma/çıkarma saati
istatistiklerine katılmaz. İçinde boşluk olan ya da belirsiz bir geçişle başlayan/biten
oturumlar prizde kalma süresi istatistiğine katılmaz ("kayıt kesintisine denk gelen N araç
sayılmadı"). Doluluk oranları yalnızca gerçekten gözlenen okumaları
sayar. Her istatistik kaç gözleme dayandığını yazar.

## Uyarı: resmi olmayan uç nokta

Veri, Ecobox'ın kendi web haritasının (harita.ecoboxsarj.com) kullandığı, girişsiz ama
**belgelenmemiş** bir API'den gelir. Ecobox bunu her an değiştirebilir ya da engelleyebilir;
kullanım koşulları bu tür otomatik okumayı açıkça düzenlemiyor. Bu yüzden servis nazik çalışır:
okuma başına tek durum isteği, varsayılan 180 sn aralık, istasyon listesi günde bir kez, zaman
aşımı ve hata durumunda 15 dakikaya kadar katlanan bekleme, kişisel bilgi içermeyen genel bir
User-Agent. Aralığı kısaltmayın.

## Şarj tahmini

Tahmin, ölçülen oturumlara oturtulmuş iki sayıyla çalışır: batarya yüzdesi başına istasyondan
**0,96 kWh** (%84'ün üstünde 1,02 kWh) ve **10,66 kW** güç; ikisi birlikte %84'e kadar yüzde
başına ~5,4 dakika (≈ saatte %11) eder. Güç, Ecobox uygulamasındaki on AC şarjın ortalamasıdır
(10,47–10,82 kW). Süreyi iki sayı birlikte belirler, yalnızca birini değiştirmek tahmini bozar.
Hepsi `.env`'de değiştirilebilir. Ücret, prizin güncel tarifesindeki
`energyPrice` ile hesaplanır ve KDV dahil kabul edilir (`PRICE_INCLUDES_VAT`).

### Ölçülen oturumlar

Yeni bir oturumda Trumore'dan birkaç yüzde/saat okuması alınırsa buraya eklenir ve sayılar
birlikte yeniden oturtulur. Takma ve çekme saatleri kaydediciden okunur.

| Tarih | Priz | Okumalar (yerel saat) | %84'e kadar dk / % | Not |
|---|---|---|---|---|
| 2026-11-13 | Ego 4 | %32 14:09 · %84 18:43 · %100 20:19 | 5,27 | fiş: 66,26 kWh (48,72 kWh %84'e kadar), ort. 10,73 kW |
| 2026-11-20 | Ego 2 | takma 10:13 (%18) · %78 15:37 · %80 15:53'ten önce · %86 16:25'te çekildi | 5,38 | fiş: 66,78 kWh, ort. 10,79 kW; tahmin %80 için 15:41 demişti, gerçek ~15:48 |
| 2026-11-24 | Ego 4 | takma 14:27 (%22) · %37 15:42 · %42 16:11 · %52 17:06 · %70 18:46 · %72 18:57 · %76 19:15 · %100 21:27 · çekme 21:29 | 5,33 | fiş: 75,27 kWh, ort. 10,71 kW; %84 üstü ~5,45 dk/%; tahmin %100 için 21:40–21:44 demişti |

31 Aralık 2026'da yeniden oturtuldu. Önceki ayar (10,6 kW, 0,94 kWh/%, üst bant 1,10 ve 1,08) bu
okumalarda ortalama 2 dakika kadar erken söylüyor, 20 Kasım'ı 8-9 dakika kaçırıyordu; o oturumun
fişi yüzde başına enerjinin düşük kaldığını gösterdi. Aralarında en az 20 puan olan okuma
çiftlerinde tipik sapma (RMS) yaklaşık 4,7 dakikadan 3 dakikaya indi, en büyüğü 7 dakika. Gücü tek
başına 10,66 yapmak ise sapmayı yaklaşık 5,5 dakikaya çıkarırdı.

%84'ün üstünde bir puan, altındakinden `TOP_BAND_TIME_FACTOR` (1,03) kat uzun sürer; bu, sayaçtaki
enerjiden ayrı tutulur (1,02 kWh/% yalnızca enerjiyi ve ücreti belirler). Üç oturumun da baştan
sona süresi ±5 dakika, enerjisi ±1,5 kWh içinde kalıyor. Bant içindeki dağılım daha belirsizdir:
13 Kasım'da %84-100 arası 17,5 kWh ölçülmüştü, bu ayar 16,3 der. Yüzdesi bilinen yalnızca üç
oturum var ve okumaların çoğu 24 Kasım'dan; yeni okumalar eklendikçe sayılar yine değişebilir.

Tahmin ayrıca aracın en geç ne zaman çekilmesi gerektiğini söyler. Kural Ecobox'ın 12.03.2025
tarihli uygulama duyurusundan: şarj bittikten sonra 30 dakika tolerans, aşılırsa bitiş anından
itibaren dakikası 2 TL işgaliye; 00:00–08:30 arası işlemez ama o aralıkta biten araç 08:30'da
çekilmiş olmalıdır (`IDLE_FEE_*`, `ecobox/idle_fee.py`). Tarifedeki `servicePrice` bu dakika
ücretine eşitse ayrıca gösterilmez. Hedef %100'ün altındaysa aracın şarj sınırının o değere
ayarlı olduğu varsayılır.
