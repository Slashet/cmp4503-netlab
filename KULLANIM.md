# CMP4503 NetLab kullanım kılavuzu

NetLab, WSL içindeki Mininet ağında paket gönderir, geçici arıza oluşturur ve ağın verdiği tepkiyi ölçer. Foundry yapılandırıldığında ajan topoloji, ping, UDP akışları ve port durumundan kanıt toplayarak teşhis koyar.

## İlk çalıştırma

Windows PowerShell'den Ubuntu'yu aç.

```powershell
wsl -d Ubuntu-24.04
```

Aşağıdaki komutları Ubuntu terminalinde çalıştır. Canlı komutlar kurulu WSL servislerine ulaşır. Servisler uygulamayı `/opt/cmp4503-netlab` altındaki kurulumdan yükler.

```bash
sudo systemctl start mininet-lab network-monitor
netlab show
netlab monitor status
sudo netlab ping h1 h3 --count 5
```

`netlab show` mevcut hostları, switch'leri ve link uçlarını gösterir. Kurulu lab'da `h1`, `s1` üzerinden `s2` üzerindeki `h3`'e ulaşır. Bu yolda sağlıklı ping çıktısında `sent` ve `received` 5, `loss_percent` 0 olur. `average_rtt_ms` gidiş-dönüş süresidir. Tam kayıpta bu alan `null` olur. `--count` 1 ile 10 arasında değer alır.

Port durumlarına, adreslere, paket ve bayt sayaçlarına bakmak için şunu çalıştır.

```bash
netlab inspect | python3 -m json.tool
```

## UDP trafik üretme

```bash
sudo netlab traffic start h1 h3 --size 128 --rate 100 --count 150
sudo netlab traffic list
```

İlk komut akışın `id` değerini döndürür. `traffic list` çıktısında o akışın `status` alanı `finished` olana kadar bekle. `sent` kaynak hostun gönderdiği, `received` hedef hostun aldığı benzersiz paket sayısıdır. `loss_percent` alıcıya tanınan 1,25 saniyelik bekleme süresinden sonra hesaplanır.

| Seçenek | Kullanım |
|---|---|
| `--size 128` | UDP yükünün bayt cinsinden boyutu. Aralık 24–1400 bayt. |
| `--rate 100` | Saniyedeki paket sayısı. Aralık 1–200 paket/s. |
| `--count 150` | Belirli sayıda paket gönderir. |
| `--duration 10` | Belirli süre boyunca gönderir. Süre saniye cinsinden. |

`--count` ve `--duration` seçeneklerinden biri kullanılır. İkisi de boş bırakıldığında akış sürekli çalışır. Akış kimliğini kullanarak durdurabilirsin.

```bash
sudo netlab traffic stop AKIS_ID
```

## Arıza oluşturma ve geri alma

Örneklerdeki `s1-eth3` ile `s2-eth3` aynı linkin iki ucu. Kendi denemelerinde uç adlarını `netlab show` çıktısından al. Aşağıdaki komutlardan birini çalıştır.

```bash
sudo netlab fault apply s1-eth3 s2-eth3 loss 25 --direction left --duration 60
sudo netlab fault apply s1-eth3 s2-eth3 delay 50 --direction left --duration 60
sudo netlab fault apply s1-eth3 s2-eth3 down --duration 85
```

| Arıza | Ne ölçülür? |
|---|---|
| `loss 25` | `h1 → h3` UDP akışında gönderilen ve alınan paketleri karşılaştır. %25 ayarlı rastgele kayıpta gerçekleşen oran örnekten örneğe değişir. |
| `delay 50` | `h1 → h3` ping RTT'sini önceki sağlıklı koşuyla karşılaştır. Örnekte bir yönde 50 ms eklenir. |
| `down` | `h1 → h3` pinginin başarısız, aynı switch üzerindeki `h1 → h2` pinginin başarılı olduğunu kontrol et. |

`left` ilk arayüzün çıkış yönünü, `right` ikinci arayüzün çıkış yönünü, `both` iki yönü seçer. `down` her iki ucu kapatır. Bir linkte aynı anda bir arıza etkindir. `--duration` saniye cinsinden otomatik geri alma süresidir.

```bash
sudo netlab fault show
sudo netlab fault clear s1-eth3 s2-eth3
sudo netlab ping h1 h3 --count 5
```

## Foundry ile teşhis

### AI sonucunu terminalde gör

Ubuntu'da iki host adı vererek yeni bir teşhis başlat. Modelin sonucu, şüpheli bağlantı ve Türkçe açıklama aynı terminalde görünür.

```bash
netlab ai h1 h5
```

Son sonucu tekrar okumak için `netlab ai`, eski tüm teşhisleri eskiden yeniye listelemek için `netlab ai logs` çalıştır. İki komut da elle başlattığın teşhisleri ve monitörün otomatik teşhislerini gösterir, yeni model çağrısı yapmaz.

```bash
netlab ai
netlab ai logs
```

Elle başlatılanlar `~/.local/state/cmp4503-netlab/ai-history.jsonl` dosyasında kullanıcıya özel saklanır. Otomatik teşhisler `/var/lib/private/cmp4503-monitor/` altında kalıcıdır ve monitör çalışırken okunabilir bir kopyası `/run/cmp4503-monitor/` altındadır. Monitör kapalıysa veya Foundry ayarı yoksa komut bunu söyler.

### Foundry ayarı ve ayrıntılı JSON çıktısı

Windows repo kökündeki `.env` dosyasında Foundry uç noktası, deployment adı ve API anahtarı veya Entra token'ı bulunmalı. Projenin **Home** sayfasından uç noktayı ve anahtarı, **Build → Models** bölümünden deployment adını al. [Microsoft Foundry portal kılavuzu](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/how-to/deploy-foundry-models)

```dotenv
NETLAB_FOUNDRY_ENDPOINT=https://KAYNAK.openai.azure.com
NETLAB_FOUNDRY_DEPLOYMENT=DEPLOYMENT_ADI
NETLAB_FOUNDRY_API_KEY=
NETLAB_FOUNDRY_TOKEN=
```

Anahtarı veya token'ı kendi `.env` dosyana gir. Yeni bir WSL kullanıcısı için bir kez aşağıdaki bağlantıyı oluştur. Bundan sonra `netlab ai h1 h5` ayarları bu dosyadan okur. Terminalde Foundry değişkenleri zaten tanımlıysa o ayarlar kullanılır.

```bash
mkdir -p ~/.config/cmp4503-netlab
ln -s /mnt/d/Dev/Linux/cmp4503-netlab/.env ~/.config/cmp4503-netlab/foundry.env
```

Modelin kullandığı ölçümleri de JSON olarak görmek için aynı Ubuntu terminalinde ortamı yükleyip `diagnose` çalıştır.

```bash
NETLAB_ENV=/mnt/d/Dev/Linux/cmp4503-netlab/.env
set -a
source <(sed 's/\r$//' "$NETLAB_ENV")
set +a
netlab diagnose h1 h3 | python3 -m json.tool
```

- `diagnosis.status` sonucu gösterir. `healthy` sağlıklı, `fault_found` arıza bulundu, `inconclusive` kanıt yetersiz veya teşhis tamamlanamadı anlamına gelir.
- `fault_type` arıza türünü, `suspected_location` tahmin edilen linki veya arayüzleri gösterir.
- `diagnosis.evidence` içindeki kimlikleri `measurements` ile eşleştirerek modelin kullandığı ölçümleri bulabilirsin.
- `error` doluysa teşhis akışındaki hatayı gösterir. Sağlayıcı hatası olduğunda önce bu alana bak.

### Monitörün otomatik teşhis çağırması

Monitör systemd altında çalışır. İlk kez yapılandırıyorsan `.env` dosyasını root erişimli servis dosyasına kopyalayıp monitörü yeniden başlat.

```bash
sudo install -D -m 0600 /mnt/d/Dev/Linux/cmp4503-netlab/.env /etc/cmp4503-netlab/monitor.env
sudo systemctl restart network-monitor
netlab monitor status
```

Monitör paket kaybı, gecikme veya bağlantı kopması gördüğünde (varsayılan olarak üst üste iki ölçümde) ajanı kendiliğinden çağırır. Elle komut gerekmez. Aynı anda tek teşhis çalışır ve iki teşhis arasında en az 30 saniye beklenir. Bekleme sırasında düzelen olaylar teşhis edilmez.

`monitor.env` zaten varsa Foundry satırlarını `sudoedit /etc/cmp4503-netlab/monitor.env` ile güncelle. Bu şekilde mevcut ölçüm eşiği ayarlarını da korursun. `.env` dosyasındaki sonraki değişiklikler servis dosyasına ayrıca aktarılır.

| Durum | Anlamı |
|---|---|
| `state=watching` | Monitör lab'a bağlı ve ölçüm yapıyor. |
| `state=lab_waiting` | Monitör lab'ın açılmasını bekliyor. |
| `agent_state=unconfigured` | Monitör ağ ölçümü yapabilir. Otomatik teşhis için Foundry ayarı gerekli. |
| `agent_state=ready` | Monitör, yeni bir doğrulanmış olayda ajanı çağırabilir. |
| `agent_state=running` | Bir olay için model çağrısı sürüyor. |

### Sunumda canlı kopma demosu

1. `netlab show` ile topolojiyi göster. `sudo netlab ping h1 h3 --count 5` ile sağlıklı sonucu al. Monitörde `watching` ve `ready` durumlarını kontrol et.
2. `sudo netlab fault apply s1-eth3 s2-eth3 down --duration 85` ile linki kapat. `h1 → h3` ile `h1 → h2` pinglerini karşılaştır.
3. `watch -n 2 netlab ai` ile son teşhisi izle. Yeni sonuç geldiğinde kaynak olarak “Monitör olayı” görünür. İzlemeyi `Ctrl+C` ile bitir.
4. `sudo netlab fault clear s1-eth3 s2-eth3` komutuyla linki geri aç. `h1 → h3` pingini tekrar çalıştır.

Açık olayın ham ölçümlerini görmek için `netlab monitor status` çıktısında `pairs[].event.trigger` alanına bak.

### Otomatik çözüm

Açıkken monitör, bir teşhisten hemen sonra arızayı kendisi geri alır ve sonucu ping ile doğrular. Varsayılan olarak kapalıdır. Ayar `/etc/cmp4503-netlab/autofix` dosyasında tutulur, yeniden başlatmadan sonra da korunur.

```bash
sudo netlab ai auto on     # aç
sudo netlab ai auto off    # kapat
netlab ai auto             # durumu göster
```

Model komut yazmaz. Python yalnız doğrulanmış ve tek bir linki gösteren teşhiste çözüm seçer. Bağlantı kopmasında linkin iki ucu açılır. Kayıp veya gecikmede o linkteki lab `netem` kuralı kaldırılır. Bu işlemler ağı yalnız sağlıklı hâle döndürür, yanlış teşhis çalışan bir linki bozamaz. Teşhis yer belirtmezse veya birden fazla link gösterirse çözüm uygulanmaz. Sonuç `netlab ai` ve `netlab ai logs` çıktısında “Otomatik çözüm” satırında, işlem kaydı `faults.jsonl` içinde `remedied` olayı olarak görünür.

Otomatik çözüm açıkken `netlab experiment run` çalışmaz, çünkü monitör deney arızalarını geri alıp sonuçları bozar.

Canlı WSL kabul testinde monitör kopmadan 4,4 saniye sonra olayı açtı. GPT‑6.2 Astra teşhisi 20,5 saniyede tamamladı ve `s1-eth3 ↔ s2-eth3` linkini doğru buldu. Bu süreler o tek koşuda ölçüldü.

## Tekrarlı deney ve rapor

Önce elle uyguladığın etkin arızaları `fault show` ve `fault clear` ile kontrol et. Deney komutu sağlıklı başlangıcı ölçer, seçilen arızayı uygular, ping ve UDP verilerini kaydeder ve ardından ağı geri açar. `--repeats` aralığı 1–10.

```bash
sudo netlab experiment run h1 h3 --kind loss --link s1-eth3 s2-eth3 \
  --value 25 --direction left --repeats 3 --measure-only
```

Yukarıdaki örnek ağ verilerini toplar. Model değerlendirmesi için `.env` dosyasını terminal ortamına yükledikten sonra `--measure-only` olmadan çalıştır.

```bash
sudo --preserve-env=NETLAB_FOUNDRY_ENDPOINT,NETLAB_FOUNDRY_DEPLOYMENT,NETLAB_FOUNDRY_API_KEY,NETLAB_FOUNDRY_TOKEN \
  netlab experiment run h1 h3 --kind down --link s1-eth3 s2-eth3 --repeats 3

sudo netlab experiment report | python3 -m json.tool
```

Sağlıklı kontrol koşusu için `--kind healthy --repeats 3` kullan. Arızalı koşular için `down`, `loss` veya `delay` ve iki arayüz adı gerekir. `loss` ve `delay` için `--value` varsayılanları sırasıyla %25 ve 50 ms'dir.

| Rapor alanı | Anlamı |
|---|---|
| `type_accuracy` | Model kullanılan arıza koşularında doğru tür oranı. |
| `location_accuracy` | Aynı koşul grubunda doğru konum oranı. |
| `diagnosis_accuracy` | Hem türün hem konumun doğru olduğu koşuların oranı. |
| `false_alarm_rate` | Sağlıklı model koşularında arıza olarak sınıflandırılanların oranı. |
| `inconclusive_or_failed` | Tamamlanamayan veya kararsız model koşularının sayısı. |
| `diagnosis_seconds` | Sonuç döndüren teşhis çağrılarının süreleri. |

`--measure-only` koşuları toplam kayıt sayısına girer. Model metrikleri model değerlendirmesi için başlatılan koşul grubuna dayanır. Rapor mevcut tüm kayıtları kapsar. Ham deney verisi `/var/lib/cmp4503-netlab/operator/experiments.jsonl`, arıza günlüğü aynı dizindeki `faults.jsonl` dosyasındadır.

## Topoloji ve servis yönetimi

`netlab show` ile boşta olan isimleri seç. Örnekte `s4` ve `h6` yeni cihazlar.

```bash
sudo netlab switch add s4
sudo netlab link add s2 s4
sudo netlab host add h6 --switch s4
sudo netlab ping h6 h1 --count 3
```

Yalnız bir linki ayırmak için `sudo netlab link remove h6-eth0 s4-eth2` kullan. Host adresini korur ve `sudo netlab link add h6 s4` ile yeniden bağlanabilir. Cihazı bağlı linkleriyle birlikte kaldırmak için `--cascade` kullan.

```bash
sudo netlab host remove h6 --cascade
sudo netlab switch remove s4 --cascade
```

Topoloji işlemleri `/var/lib/cmp4503-netlab/topology.json` dosyasına kalıcı olarak yazılır. Switch'ler arası L2 döngüsü oluşturan link eklemeleri reddedilir. Geçici arızalar ve çalışan UDP akışları lab kapanınca sona erer.

| İşlem | Komut |
|---|---|
| İki servisi birlikte başlat | `sudo systemctl start cmp4503.target` |
| İki servisi birlikte durdur | `sudo systemctl stop cmp4503.target mininet-lab network-monitor` |
| Yalnız monitörü durdur | `sudo systemctl stop network-monitor` |
| Lab günlüğünü izle | `sudo journalctl -u mininet-lab -f` |
| Monitör günlüğünü izle | `sudo journalctl -u network-monitor -f` |

## Başka bir Ubuntu 24.04 kurulumuna taşıma

Güncel kaynak deponun kökünde paketi oluştur ve yerel dosyadan kur. Sürüm argümanı çıktıdaki paket adını belirler.

```bash
sh packaging/build-deb /tmp/netlab-build 0.1.1
sudo apt install /tmp/netlab-build/cmp4503-netlab_0.1.1_all.deb
netlab show
```

İlk kurulum örnek topolojiyi oluşturur. Yükseltme kayıtlı topolojiyi kullanır. Foundry ayarını otomatik teşhis için yeni makinede de servis dosyasına ekleyebilirsin.

## Sık karşılaşılan durumlar

| Belirti | Kontrol |
|---|---|
| `netlab: command not found` | Komutu Ubuntu terminalinde çalıştır. Yeni bir Ubuntu kurulumunda önce yerel `.deb` paketini kur. |
| Canlı topoloji okunamıyor | `systemctl status mininet-lab` ile lab'ı, `sudo journalctl -u mininet-lab -n 30` ile başlangıç günlüğünü kontrol et. |
| Yönetim komutu izin hatası veriyor | Komutu Ubuntu içinde `sudo netlab …` olarak çalıştır. |
| `agent_state=unconfigured` | `/etc/cmp4503-netlab/monitor.env` içindeki Foundry alanlarını kontrol et ve monitörü yeniden başlat. |
| Foundry `HTTP 401` veya `403` | Anahtarın veya token'ın doğru Azure kaynağına ait olduğunu ve model erişim yetkisini kontrol et. |
| Deney sağlıklı başlangıç bulamadı | Etkin arıza listesini ve seçilen iki host arasındaki ping sonucunu kontrol et. |
