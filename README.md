# CMP4503 NetLab

Tek Ubuntu 24.04 makinesinde çalışan Mininet laboratuvarı. Lab servisi ağı ve arıza araçlarını yönetir. Ayrı izleyici servisi trafiği gözlemler, sınırlı ping ölçer ve yapılandırıldığında Foundry ajanını çağırır.

İlk çalıştırma, canlı teşhis demosu ve deney raporu için [kullanım kılavuzuna](KULLANIM.md) bak.

## Kurulum

```bash
sh packaging/build-deb /tmp/netlab-build
sudo apt install /tmp/netlab-build/cmp4503-netlab_0.1.0_all.deb
netlab show
netlab monitor status
```

İlk kurulum örnek topolojiden durum dosyası oluşturur ve `cmp4503.target` grubunu etkinleştirir. Yükseltme mevcut `/var/lib/cmp4503-netlab/topology.json` dosyasını kullanır. Paket kaldırılırken de topoloji ve deney kayıtları diskte kalır.

```bash
sudo systemctl stop network-monitor
sudo systemctl start network-monitor
sudo systemctl stop cmp4503.target
sudo systemctl start cmp4503.target
```

Tek servis ayrı durdurulabilir. Lab kapalıyken monitör `lab_waiting` durumunu gösterir. Önceden elle kurulan `/etc/systemd/system` tanımları paketle gelen `/usr/lib/systemd/system` tanımlarına göre önceliklidir.

## Ağ deneyi

```bash
netlab inspect
sudo netlab ping h1 h3 --count 5
sudo netlab traffic start h1 h3 --size 128 --rate 100 --count 150
sudo netlab traffic list
sudo netlab fault apply s1-eth3 s2-eth3 loss 25 --direction left --duration 60
sudo netlab traffic start h1 h3 --rate 100 --count 150
sudo netlab traffic list
sudo netlab fault show
sudo netlab fault clear s1-eth3 s2-eth3
```

UDP akışı `--count` veya `--duration` ile biter. İkisi boş bırakılırsa `traffic stop ID` ile durdurulur. `sent` kaynakta gönderilen, `received` hedefte teslim edilen benzersiz paket sayısıdır. Son kayıp oranı alıcıya tanınan 1,25 saniyelik bekleme penceresinden sonra hesaplanır.

Arıza türleri `loss YÜZDE`, `delay MS` ve `down`. `left` ve `right` komutta yazılan arayüzün çıkışını seçer. `down` her iki ucu kapatır. Bir linkte bir etkin arıza uygulanabilir. Servis yeniden başladığında ağ kayıtlı topolojiden ve etkin arıza olmadan kurulur.

`inspect` kalıcı topolojiye ek olarak canlı adresleri, port durumunu, zaman damgalı sayaçları ve IP akış gözlemlerini döndürür. Pasif yakalama her linkin bir ucunu izler ve paket içeriğini saklamaz. Aynı paket birden fazla linkte görünebilir. Gözlem başına yakalama kayıpları ve kapasite dolduğunda `overflow` satırları raporlanır.

## Topoloji yönetimi

```bash
sudo netlab switch add s3
sudo netlab link add s2 s3
sudo netlab host add h5 --switch s3
sudo netlab link remove h5-eth0 s3-eth2
sudo netlab link add h5 s3
sudo netlab host remove h5 --cascade
sudo netlab switch remove s3 --cascade
```

Cihaz silme işleminde `--cascade` bağlı linkleri de kaldırır. Bir switch silindiğinde diğer uçlardaki hostlar adreslerini korur. Yeniden bağlamak için `link add HOST SWITCH` kullanılabilir. Aynı cihazı veya linki tekrar silmek `removed: false` döndürür. Switch’ler arası bağlantılar döngüsüz tutulur. Dinamik işlemlerde ilk boş port, DPID ve IP tekrar kullanılabilir.

## Foundry ve değerlendirme

`/etc/cmp4503-netlab/monitor.env` dosyasını root sahipliğinde ve `0600` izinle oluştur. Uç nokta ve deployment’i mevcut Azure Foundry kaynağından al. API anahtarını veya geçerli Entra erişim belirtecini yerel yapılandırmaya ekle. [Microsoft Foundry Chat Completions REST referansı](https://learn.microsoft.com/en-us/azure/foundry/openai/latest)

```text
NETLAB_FOUNDRY_ENDPOINT=https://RESOURCE.openai.azure.com
NETLAB_FOUNDRY_DEPLOYMENT=DEPLOYMENT_NAME
NETLAB_FOUNDRY_API_KEY=
```

Alternatif kimlik doğrulama alanı `NETLAB_FOUNDRY_TOKEN`. Dosya değişince `sudo systemctl restart network-monitor` çalıştır. Doğrudan teşhis için aynı ayarları komutun ortamına yükle ve `netlab diagnose h1 h3` çalıştır. Ajan yalnızca topoloji, ping, port durumu ve UDP özetlerinden kanıt toplar. Modelin seçebileceği araçlar ve süre sınırlıdır.

```bash
sudo --preserve-env=NETLAB_FOUNDRY_ENDPOINT,NETLAB_FOUNDRY_DEPLOYMENT,NETLAB_FOUNDRY_API_KEY \
  netlab experiment run h1 h3 --kind loss --link s1-eth3 s2-eth3 --repeats 3
sudo netlab experiment run h1 h3 --kind healthy --measure-only --repeats 3
sudo netlab experiment report
```

`--measure-only` ağ ölçümlerini kaydeder. Diğer koşular her tekrar için yeni bir model oturumu açar. Operatör kayıtları `/var/lib/cmp4503-netlab/operator/` altında saklanır. Teşhis raporu tür ve konum doğruluğunu, süreleri ve sağlıklı koşul yanlış alarm oranlarını hesaplar.

İzleyici ayarları `NETLAB_INTERVAL`, `NETLAB_PING_COUNT`, `NETLAB_LOSS_THRESHOLD`, `NETLAB_DELAY_THRESHOLD_MS` ve `NETLAB_CONFIRM_WINDOWS` ortam değişkenleriyle yapılır. Varsayılanlar sırasıyla 0,75 saniye, 3 paket, %20 kayıp, 20 ms ve 2 ölçüm penceresi.

## WSL ağ doğrulaması

Ubuntu 24.04 üzerinde iki ayrı switch bağlantısıyla her koşul üç kez ölçüldü.

| Koşul | UDP teslimi | Ping |
|---|---:|---|
| Sağlıklı | 150/150, üç koşu | 5/5 |
| Sol uçta %25 kayıp | 116/150, 110/150, 115/150 | Kayıp değerlendirmesi UDP örneğine dayandı |
| Sol uçta 50 ms ek gecikme | 150/150, üç koşu | 50,171–50,193 ms RTT |
| Link kopması | 0/150, üç koşu | 0/5, RTT yok |

Tüm koşuların sonunda ping 5/5 yanıt aldı. Foundry bağlantısı için yerel yapılandırma gerektiğinden bu tablodaki koşular yalnız ağ ölçümü içeriyor.

```bash
python3 -B -m unittest discover -s tests -v
```
