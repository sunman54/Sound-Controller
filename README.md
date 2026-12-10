# SoundController — Yazılım Mimarisi ve Geliştirme Planı

> [!NOTE]
> Bu mimari doküman, mevcut çalışma ortamı (`Windows 11 — Microsoft Windows NT 10.0.26300.0`, `uv 0.10.9`, boş proje dizini `d:\Code\SoundController`) ve **mümkün olduğunca yalnızca Python kullanma** kısıtı esas alınarak hazırlanmıştır.

> [!TIP]
> **Uygulama tamamlandı.** Aşağıdaki Faz 0–4 kapsamındaki bileşenler hayata geçirildi:
> CLI, sistem tepsisi + 3 sekmeli Flyout, cihaz/uygulama ses kontrolü, per-app yönlendirme,
> profiller, otomatik kurallar, global kısayollar, canlı peak meter, yönetim/teşhis penceresi,
> Windows başlangıcında çalışma ve PyInstaller derleme betiği. Kurulum ve kullanım için
> [bölüm 8](#8-kurulum-ve-kullanım) ve [bölüm 9](#9-test-ve-derleme)'a bakın.

---

## 1. Gereksinim Analizi ve Teknik Fizibilite

### 1.1 Temel Gereksinimler
1. **Cihaz Envanteri ve Sınıflandırma:** Fiziksel donanım (kulaklık, hoparlör, USB DAC, mikrofon) ile sanal ses aygıtlarının (VB-Cable, VoiceMeeter, OBS Virtual Audio, SteelSeries Sonar, Bluetooth profilleri vb.) tespit edilmesi, etiketlenmesi, gizlenebilmesi ve tak-çıkar (hot-plug) olaylarının anlık izlenmesi.
2. **Hızlı Geçiş (Quick Switch):** Varsayılan çalma (Render) ve kayıt (Capture) aygıtları arasında (hem *Multimedia/Console* hem *Communications* rolleri için) tek tıkla, sistem tepsisinden (Tray) veya global kısayolla geçiş.
3. **Cihaz ve Uygulama Bazlı Ses Kontrolü:** Her aygıtın ve aktif ses oturumu (Audio Session) açan her uygulamanın ses yüksekliğini ayarlama, sessize alma (mute) ve anlık ses düzeyi ölçümü (peak meter).
4. **Uygulama Bazlı Çıkış Yönlendirme (Per-App Routing):** Farklı uygulamaları (ör. Discord, Spotify, tarayıcı, oyunlar) farklı ses çıkış aygıtlarına dinamik olarak yönlendirme.
5. **Otomasyon ve Profiller:** "Toplantı", "Oyun", "Kayıt" gibi profiller ve cihaz/uygulama olaylarına bağlı otomatik yönlendirme kuralları.

### 1.2 "Saf Python" Kısıtının Windows Ses Altyapısındaki Gerçekliği

Windows işletim sisteminde ses yönetimi üç farklı API yüzeyine bölünmüştür. Harici C++ DLL veya 3. parti CLI araçları (`nircmd`, `SoundVolumeView` vb.) yazmadan **tamamen Python** ile kalabilmek için aşağıdaki mekanizmalar kullanılacaktır:

| Yetenek | Windows Altyapısı | Saf Python Çözümü | Risk / Mimari Önlem |
| :--- | :--- | :--- | :--- |
| **Cihaz Listeleme, Ses & Mute, Uygulama Oturumları, Peak Meter** | Windows Core Audio COM (`MMDeviceEnumerator`, `IAudioEndpointVolume`, `IAudioSessionManager2`, `ISimpleAudioVolume`, `IAudioMeterInformation`) | `pycaw` + `comtypes` + `IMMNotificationClient` / `IAudioSessionEvents` | Düşük risk. Belgelenmiş resmi COM arayüzleridir. |
| **Varsayılan Ses Aygıtını Değiştirme** | Belgelenmemiş `IPolicyConfig` COM arayüzü | `comtypes` ile doğrudan Python içinden COM vtable çağrısı | Orta-Düşük risk. Yıllardır stabil çalışan yöntemdir; `PolicyAdapter` arkasında izole edilir. |
| **Uygulama Bazlı Çıkış Yönlendirme (Per-App Routing)** | Belgelenmemiş WinRT / COM `AudioPolicyConfig` (`SetPersistedDefaultAudioEndpoint`) | `ctypes` (`combase.dll` -> `RoGetActivationFactory`) + `comtypes` vtable bağlama | **Yüksek teknik dikkat gerektirir.** Windows 10/11 derlemeleri arasında dahili vtable düzeni değişebilir. **Faz 0 (Spike)** aşamasında mevcut `10.0.26300` derlemesinde doğrulanacak ve sürüm adaptörü + güvenli fallback ile korunacaktır. |
| **Global Kısayollar & Tek Örnek Kilidi** | Win32 `RegisterHotKey`, `CreateMutexW` | `ctypes` (`user32.dll`, `kernel32.dll`) + Qt Native Event Filter | Düşük risk. Düşük seviyeli klavye hook'u gerektirmez (oyun/anti-cheat dostu). |

> [!IMPORTANT]
> Uygulama bazlı yönlendirmenin bazı Windows güncellemelerinde veya korumalı UWP/özel sürücülü süreçlerde API değişikliğinden etkilenme ihtimaline karşı, yönlendirme katmanı **Adapter Pattern** ile soyutlanacaktır. Doğrudan çağrının desteklenmediği bir senaryoda kullanıcıya anlamlı hata bildirimi ve hızlı fallback (ilgili Windows Ses Karıştırıcısı ayar sayfasını açma) sunulacaktır.

---

## 2. Önerilen Teknoloji Yığını (Pure Python Stack)

- **Python & Bağımlılık Yönetimi:** Python `>=3.11`, paket/ortam yönetimi için sistemde kurulu olan **`uv`** (`pyproject.toml` + `uv.lock`).
- **Windows Ses & Sistem Katmanı:**
  - `pycaw` & `comtypes`: Core Audio API kontrolü ve COM olay dinleyicileri.
  - `ctypes` (standart kütüphane): `IPolicyConfig`, `AudioPolicyConfig` (WinRT aktivasyonu), PnP/ikon/process metadata okuma, Win32 `RegisterHotKey` ve tek-örnek Mutex.
  - `psutil`: Süreç (PID) adı, çalıştırılabilir dosya yolu ve ebeveyn/çocuk süreç eşleştirmesi (aynı uygulamanın birden fazla ses oturumunu gruplamak için).
- **Masaüstü Arayüzü (UI) & Sistem Tepsisi (Tray):**
  - **`PySide6` (Qt 6)**: Hem sistem tepsisi (`QSystemTrayIcon`), hem görev çubuğu üzerinden açılan hızlı **Flyout** penceresi, hem de detaylı ayar/kural penceresi tek bir event loop içinde yönetilir.
- **Konfigürasyon & Veri Doğrulama:**
  - `pydantic` v2: Ayarlar, cihaz takma adları, sanal/donanım sınıflandırma kuralları, profiller ve kısayol şemaları.
  - `platformdirs`: Ayar ve log dosyalarının standart `%LOCALAPPDATA%` / `%APPDATA%` yollarına yazılması.
- **Kalite, Tip Güvenliği & Test:**
  - `ruff` (linter & formatter), `pyright` veya `mypy` (katı tip kontrolü), `pytest` (unit + mock COM + donanım entegrasyon testleri).
- **Dağıtım (Opsiyonel Son Faz):**
  - `PyInstaller` veya `Nuitka` (geliştirme boyunca sadece `uv run` ile çalışılır).

---

## 3. Sistem Mimarisi

Uygulama, Windows COM thread modelinin (STA vs MTA) yol açabileceği kilitlenmeleri ve arayüz donmalarını önlemek için **Katmanlı + Olay Güdümlü (Event-Driven) + Tek COM Worker Thread** mimarisiyle tasarlanır.

### 3.1 Bileşen ve Veri Akışı Diyagramı

```mermaid
flowchart TB
    subgraph UI["Sunum Katmanı (PySide6 - Main STA Thread)"]
        Tray["Sistem Tepsisi (QSystemTrayIcon)"]
        Flyout["Hızlı Kontrol Penceresi (Flyout)"]
        SettingsUI["Detaylı Mikser, Profil ve Kural Arayüzü"]
        HotkeyFilter["Win32 WM_HOTKEY Event Filter"]
    end

    subgraph App["Uygulama Katmanı (Application Services)"]
        StateStore["AudioStateStore (Anlık Durum Önbelleği)"]
        Dispatcher["Command Dispatcher"]
        RuleEngine["Otomatik Kural & Profil Motoru"]
        ConfigRepo["SettingsRepository (Pydantic + JSON)"]
    end

    subgraph Domain["Alan Katmanı (Saf Python - OS Bağımsız)"]
        Models["Modeller (Device, Session, Profile, Rule)"]
        Classifier["Cihaz Sınıflandırıcı (Fiziksel / Sanal)"]
    end

    subgraph Infra["Altyapı Katmanı (Windows COM Worker Thread - MTA)"]
        Worker["Dedicated COM Audio Worker & Queue"]
        Enumerator["DeviceEnumerator + IMMNotificationClient"]
        Volume["EndpointVolume & SessionManager2 + PeakMeter"]
        Switcher["PolicySwitcher (IPolicyConfig)"]
        Router["AppRouterAdapter (AudioPolicyConfig)"]
        ProcResolver["Process & Icon Resolver"]
    end

    Tray --> Flyout
    Flyout --> Dispatcher
    SettingsUI --> Dispatcher
    HotkeyFilter --> Dispatcher

    Dispatcher --> RuleEngine
    Dispatcher --> Worker
    RuleEngine --> ConfigRepo
    RuleEngine --> Worker

    Worker --> Enumerator
    Worker --> Volume
    Worker --> Switcher
    Worker --> Router
    Worker --> ProcResolver

    Enumerator -. "Domain Events" .-> StateStore
    Volume -. "Volume / Session Events" .-> StateStore
    StateStore -. "Qt Signals (Throttled)" .-> UI
    StateStore -. "Session / Device Triggers" .-> RuleEngine
    Models --- StateStore
    Classifier --- Enumerator
```

### 3.2 Kritik Eşzamanlılık (Concurrency) Modeli

```mermaid
sequenceDiagram
    participant UI as "UI Thread (Qt STA)"
    participant Bus as "AudioService / Queue"
    participant COM as "AudioEngine Worker (MTA)"
    participant Win as "Windows Core Audio"

    Note over COM,Win: "CoInitializeEx(COINIT_MULTITHREADED)"
    Win-->>COM: "IMMNotificationClient / IAudioSessionEvents Callback"
    COM->>COM: "COM verisini saf Domain DTO'ya dönüştür"
    COM-->>Bus: "DomainEvent yayınla (DeviceAdded / VolumeChanged)"
    Bus-->>UI: "Thread-safe Qt Signal ile UI güncelle"

    UI->>Bus: "Command gönder (RouteAppToDevice)"
    Bus->>COM: "Komut kuyruğuna ekle"
    COM->>Win: "AudioPolicyConfig / IPolicyConfig çağrısı"
    Win-->>COM: "Sonuç / HRESULT"
    COM-->>Bus: "CommandResult veya güncellenmiş State Event"
```

> [!WARNING]
> **Mimari Altın Kural:** UI katmanı **asla** bir `comtypes` işaretçisine veya `pycaw` nesnesine doğrudan erişmez. Tüm COM referansları yalnızca `AudioEngine Worker` thread'i içinde oluşturulur ve tüketilir; katmanlar arası yalnızca değişmez (immutable) Python `dataclass` / `BaseModel` nesneleri taşınır.

---

## 4. Proje Klasör Yapısı (`d:\Code\SoundController`)

```text
SoundController/
├── pyproject.toml                  # uv, bağımlılıklar, ruff, pyright ve pytest ayarları
├── uv.lock                         # Kilitli bağımlılık sürüm grafiği
├── README.md
├── assets/
│   ├── icons/                      # Uygulama, tray (mute/unmute/uyarı) ve sanal/donanım ikonları
│   └── themes/                     # QSS tema dosyaları (Windows 11 Dark / Light)
├── src/
│   └── soundcontroller/
│       ├── __init__.py
│       ├── main.py                 # Uygulama giriş noktası (Mutex, logging, DI wiring)
│       ├── cli.py                  # Arayüzsüz test ve otomasyon CLI aracı
│       │
│       ├── domain/                 # Saf Python, Windows bağımsız iş kuralları ve modeller
│       │   ├── __init__.py
│       │   ├── models.py           # AudioDevice, AudioSession, AudioProfile, RoutingRule, DeviceKind
│       │   ├── enums.py            # AudioFlow (Render/Capture), AudioRole (Console/Comm), DeviceState
│       │   ├── events.py           # DomainEvent tipleri (DeviceChanged, SessionUpdated, PeakLevelUpdated)
│       │   ├── commands.py         # SwitchDeviceCmd, SetVolumeCmd, RouteAppCmd, ApplyProfileCmd
│       │   ├── classifier.py       # Sanal vs Fiziksel cihaz sınıflandırma kuralları + override desteği
│       │   └── exceptions.py       # Alan özel istisnalar (DeviceNotFound, RoutingUnsupportedError)
│       │
│       ├── application/            # Use-case orkestrasyonu, durum yönetimi, kurallar
│       │   ├── __init__.py
│       │   ├── state_store.py      # Thread-safe anlık cihaz/oturum önbelleği
│       │   ├── audio_service.py    # Komut yönlendirme, hata yönetimi, UI köprüsü
│       │   ├── profile_service.py  # Profilleri kaydetme ve toplu uygulama
│       │   ├── rule_engine.py      # Uygulama açılışı veya cihaz bağlantısında otomatik yönlendirme
│       │   └── settings_store.py   # Atomik JSON ayar okuma/yazma ve şema migrasyonu
│       │
│       ├── infrastructure/         # OS / Dış sistem adaptörleri
│       │   ├── __init__.py
│       │   ├── logging_setup.py    # Döner (rotating) dosya logları + teşhis çıktısı
│       │   └── windows/
│       │       ├── __init__.py
│       │       ├── com_worker.py       # Dedike MTA COM thread, mesaj döngüsü ve komut kuyruğu
│       │       ├── com_helpers.py      # HRESULT kontrolü, güvenli COM release, retry yardımcıları
│       │       ├── device_adapter.py   # IMMDeviceEnumerator, PropertyStore, IMMNotificationClient
│       │       ├── volume_adapter.py   # IAudioEndpointVolume, IAudioMeterInformation, ISimpleAudioVolume
│       │       ├── session_adapter.py  # IAudioSessionManager2, IAudioSessionNotification, gruplama
│       │       ├── policy_adapter.py   # IPolicyConfig (varsayılan çalma/kayıt cihazı değiştirme)
│       │       ├── router_adapter.py   # AudioPolicyConfig (SetPersistedDefaultAudioEndpoint) + Fallback
│       │       ├── process_resolver.py # PID -> exe adı, yolu, uygulama ikonu önbelleği
│       │       ├── hotkey_adapter.py   # Win32 RegisterHotKey + Qt native event köprüsü
│       │       └── single_instance.py  # Win32 Named Mutex + ikinci açılışta mevcut pencereyi öne getirme
│       │
│       └── ui/                     # İnce PySide6 (Qt 6) arayüz katmanı
│           ├── __init__.py
│           ├── tray_manager.py     # QSystemTrayIcon, dinamik menü, ikon durumu
│           ├── flyout_window.py    # Görev çubuğu üstünde açılan hızlı mikser & cihaz değiştirici
│           ├── main_window.py      # Gelişmiş ayarlar: Cihaz yönetimi, Kurallar, Kısayollar, Teşhis
│           ├── bridge.py           # DomainEvent -> Qt Signal dönüşümü ve PeakMeter throttle kontrolü
│           └── widgets/
│               ├── device_row.py   # Cihaz kartı (Fiziksel/Sanal rozeti, slider, mute, varsayılan butonu)
│               ├── session_row.py  # Uygulama satırı (ikon, slider, mute, çıkış yönlendirme dropdown'u)
│               └── peak_meter.py   # Düşük maliyetli QPainter tabanlı anlık ses seviyesi çubuğu
│
├── scripts/
│   └── spike_windows_audio.py      # Faz 0 donanım/OS doğrulama (PoC) betikleri
└── tests/
    ├── unit/                       # Domain, classifier, rule_engine, settings_store testleri
    ├── integration/                # Mock COM & gerçek Windows smoke testleri
    └── conftest.py
```

---

## 5. Temel Mimari Tasarım Kararları

### 5.1 Sanal vs Fiziksel Cihaz Ayırımı (`domain/classifier.py`)
Windows'ta sanal aygıtlar genellikle şu özelliklerden ayırt edilebilir:
- `PKEY_Device_EnumeratorName` (`SWD`, `ROOT`, `HDAUDIO`, `USB`, `BTHENUM` vb.)
- Sürücü / arayüz açıklaması ve bilinen sanal sürücü imzaları (VB-Audio, VoiceMeeter, OBS, Elgato Wave Link, SteelSeries Sonar, Krisp, NVIDIA Broadcast, Virtual Audio Cable)
- **Tasarım:** Otomatik sezgisel sınıflandırıcı (`Physical`, `Virtual`, `Bluetooth`, `Unknown`) ilk etiketi üretir; ancak kullanıcı arayüzünden herhangi bir aygıtın kategorisini, görünen adını, ikonunu veya gizlilik durumunu (`hidden: bool`) kalıcı olarak ezebilir (override).

### 5.2 Uygulama Bazlı Oturum Gruplama ve Yönlendirme
- **Gruplama:** Chrome, Edge veya oyun motorları birden fazla audio session açabilir. `session_adapter.py`, `IAudioSessionControl2.GetGroupingParam()` ve `exe_path` kombinasyonuyla oturumları mantıksal tek bir uygulama kartında toplayabilir (isteğe bağlı "Gelişmiş: Alt süreçleri ayrı göster" seçeneği ile).
- **Yönlendirme (`router_adapter.py`):**
  - `RouterCapabilities` kontrolü başlangıçta çalıştırılır.
  - Doğrudan `SetPersistedDefaultAudioEndpoint(pid, flow, role, device_id)` çağrısı `AudioPolicyConfig` üzerinden yapılır.
  - Bir uygulama "Sistem Varsayılanı"na döndürülmek istendiğinde kalıcı yönlendirme kaydı temizlenir (`""` / reset).
  - **Otomatik Kural Tetikleyici:** Bir kullanıcı "Discord her zaman VoiceMeeter Aux'a gitsin" kuralı tanımladığında, `rule_engine.py` yeni bir `SessionCreated` olayı yakaladığı anda `RouteAppCmd` üretir.

### 5.3 Performans ve Sıfır-Boşta-CPU Stratejisi
- **Ses & Cihaz Değişimleri:** Polling (döngüyle sürekli sorgulama) yapılmaz; `IMMNotificationClient` ve `IAudioSessionEvents` ile tamamen **event-driven** çalışılır.
- **Peak Meter (Canlı Ses Çubukları):** `IAudioMeterInformation.GetPeakValue()` polling gerektirir. Ancak bu polling **yalnızca Flyout veya Ana Pencere görünür (`isVisible()`) olduğunda** ~30 Hz (33 ms) ile aktif edilir; pencere kapandığı anda timer durdurulur. Böylece arka planda CPU kullanımı ~%0 seviyesinde kalır.
- **Sürükleme (Slider Drag) Koruması:** Kullanıcı slider'ı sürüklerken Windows'tan geri dönen `OnSimpleVolumeChanged` event'lerinin slider'ı titretmesini engellemek için kısa bir yerel debounce / kaynak etiketi (echo suppression) uygulanır.

### 5.4 Mimari Karar Kayıtları (ADR Özeti)

1. **ADR-01 — UI Çatısı olarak PySide6 Seçimi:** `CustomTkinter` modern Windows 11 Flyout/HiDPI/sistem tepsisi entegrasyonunda sınırlı kalırken, WebView tabanlı çözümler RAM/başlangıç yükü getirir. `PySide6`, yerleşik `QSystemTrayIcon`, Win32 native event filter (`WM_HOTKEY`) ve akıcı özel widget'ları tek süreçte sunar.
2. **ADR-02 — Dedike MTA COM Worker Thread:** `pycaw`/`comtypes` callback'leri MTA thread'lerinden gelirken Qt UI thread'i STA'dır. Tek COM thread + kuyruk modeli, `RPC_E_CHANGED_MODE` ve rastgele kilitlenmeleri ortadan kaldırır.
3. **ADR-03 — Uygulama Yönlendirme İzolasyonu:** Undocumented WinRT/COM arayüzü yalnızca `router_adapter.py` içinde tutulur; olası OS güncelleme kırılmaları diğer modülleri etkilemez.

---

## 6. Fazlı Geliştirme Planı (Roadmap)

### Faz 0: Ortam Kurulumu ve Teknik Doğrulama (Spike / PoC)
- **Hedef:** Mimari riskleri tek satır UI kodu yazmadan önce sıfırlamak.
- **Görevler:**
  1. `uv init` ile `pyproject.toml` oluşturma; `pycaw`, `comtypes`, `psutil`, `pydantic`, `PySide6`, `platformdirs` ve dev araçlarını (`ruff`, `pyright`, `pytest`) kurma.
  2. `scripts/spike_windows_audio.py` ile mevcut `Windows 11 (10.0.26300)` üzerinde 3 kritik doğrulama:
     - Tüm fiziksel/sanal giriş-çıkış aygıtlarını ve PnP özelliklerini okuma.
     - `IPolicyConfig` üzerinden varsayılan çalma ve kayıt aygıtını hatasız değiştirme.
     - `AudioPolicyConfig` (`SetPersistedDefaultAudioEndpoint`) ile açık bir uygulamanın (ör. tarayıcı veya medya oynatıcı) ses çıkışını anlık olarak başka cihaza yönlendirme.
- **Çıkış Kriteri:** Her 3 mekanizmanın mevcut Windows sürümünde çalıştığının kanıtlanması (veya `AudioPolicyConfig` vtable sürümünün netleştirilmesi).

### Faz 1: Çekirdek Ses Motoru ve CLI (Headless Engine)
- **Hedef:** Arayüzden tamamen bağımsız, kararlı ve test edilebilir arka uç.
- **Görevler:**
  1. `domain/` katmanı (modeller, olaylar, komutlar, sanal/fiziksel sınıflandırıcı).
  2. `com_worker.py` ve `device/volume/session/policy/router` adaptörlerinin geliştirilmesi.
  3. Hot-plug (`IMMNotificationClient`) ve dinamik oturum (`IAudioSessionNotification`) dinleyicilerinin bağlanması.
  4. `cli.py` ile komut satırından cihaz listeleme, geçiş yapma, uygulama sesi kısma ve yönlendirme testleri.
  5. Unit testler (sınıflandırıcı, kural motoru, mock adaptörlerle state store).
- **Çıkış Kriteri:** CLI üzerinden cihazlar arası geçiş, uygulama ses kontrolü ve yönlendirmenin tak-çıkar senaryolarında çökmeden çalışması.

### Faz 2: Sistem Tepsisi ve Hızlı Flyout Arayüzü (MVP)
- **Hedef:** Günlük kullanıma hazır masaüstü deneyimi.
- **Görevler:**
  1. `PySide6` uygulama döngüsü, `single_instance.py` (Mutex) ve `tray_manager.py`.
  2. Görev çubuğu üstünde açılan kompakt `flyout_window.py`:
     - Hızlı Çıkış & Giriş cihazı seçimi (Favoriler ve Sanal/Donanım rozetleri).
     - Seçili cihazın master ses slider'ı ve mute düğmesi.
     - Aktif ses oturumları listesi (ikon + ses slider + mute + **çıkış cihazı seçme dropdown'u**).
  3. `settings_store.py` ile cihaz gizleme, özel ad verme ve pencere konumu kalıcılığı.
- **Çıkış Kriteri:** Sistem tepsisinden tek tıkla açılan Flyout üzerinden 1 saniye altında cihaz geçişi ve uygulama yönlendirme yapılabilmesi.

### Faz 3: Profiller, Otomatik Kurallar ve Global Kısayollar
- **Hedef:** Kullanıcının iş akışını otomatikleştiren akıllı özellikler.
- **Görevler:**
  1. **Profil Motoru:** Tek tıkla varsayılan giriş/çıkış + belirli uygulamaların yönlendirmesi + ses seviyelerini uygulama.
  2. **Otomatik Kural Motoru (`rule_engine.py`):** "Uygulama açıldığında X çıkışına yönlendir" ve "X cihazı bağlandığında varsayılan yap" kuralları.
  3. **Global Kısayollar (`hotkey_adapter.py`):** Cihazlar arası sırayla geçiş (cycle), aktif mikrofonu sustur/aç (Push-to-Mute / Toggle Mute) ve profil tetikleme.
- **Çıkış Kriteri:** Kısayol ile cihaz değiştirme ve uygulama açıldığında otomatik yönlendirmenin arka planda sorunsuz tetiklenmesi.

### Faz 4: Gelişmiş Yönetim Arayüzü, Canlı Peak Meter ve Paketleme
- **Hedef:** Cilalanmış son kullanıcı ürünü.
- **Görevler:**
  1. Görünürlük odaklı (0% boşta CPU) canlı `peak_meter.py` widget'ları.
  2. `main_window.py`: Cihaz düzenleyici (gizle/göster, sanal/donanım etiketi düzelt, yeniden adlandır), profil/kural editörü, kısayol atama ve teşhis/log sekmesi.
  3. Windows başlangıcında otomatik çalıştırma seçeneği ve `PyInstaller` ile tek paket dağıtım betiği.
- **Çıkış Kriteri:** Tüm birim/entegrasyon testlerinin geçmesi, düşük bellek/CPU profili ve taşınabilir `.exe` çıktısı.

---

## 7. Gerçekleme Durumu (Faz 0–4)

| Alan | Durum | Konum |
| :--- | :--- | :--- |
| Faz 0 spike (cihaz listesi, `IPolicyConfig`, `AudioPolicyConfig`) | ✅ | `scripts/spike_windows_audio.py` |
| Domain modelleri, olaylar, komutlar, sınıflandırıcı | ✅ | `src/soundcontroller/domain/` |
| Dedike MTA COM worker, hot-plug ve oturum olayları | ✅ | `infrastructure/windows/com_worker.py`, `*_adapter.py` |
| CLI (cihaz, oturum, geçiş, ses, mute, yönlendirme, izleme) | ✅ | `src/soundcontroller/cli.py` |
| Sistem tepsisi + 3 sekmeli Flyout, canlı peak meter | ✅ | `ui/tray_manager.py`, `ui/flyout_window.py`, `ui/widgets/peak_meter.py` |
| Profiller (kaydet/uygula/düzenle/sil) | ✅ | `application/profile_service.py`, `ui/main_window.py` |
| Otomatik kurallar (uygulama açılışı / cihaz bağlanması) | ✅ | `application/rule_engine.py` |
| Global kısayollar (Win32 `RegisterHotKey`) | ✅ | `infrastructure/windows/hotkey_adapter.py` |
| Yönetim/teşhis penceresi, cihaz gizleme/alias/tür override | ✅ | `ui/main_window.py` |
| Windows başlangıcında çalışma (`HKCU\...\Run`) | ✅ | `infrastructure/windows/startup.py` |
| Uygulama/tray ikonları ve `.exe` derleme betiği | ✅ | `assets/icons/`, `build.bat` |

## 8. Kurulum ve Kullanım

```powershell
# Bağımlılıkları kur
uv sync

# Arayüzü (sistem tepsisi) başlat
uv run soundcontroller
# veya
uv run soundcontroller-gui

# Arayüzsüz kullanım
uv run soundcontroller devices
uv run soundcontroller sessions --all
uv run soundcontroller switch "Headphones" --role default
uv run soundcontroller volume "Speakers" 40
uv run soundcontroller mute "Microphone" --unmute
uv run soundcontroller app-volume chrome 30
uv run soundcontroller route "spotify" "VoiceMeeter Aux"
uv run soundcontroller route "spotify" default
uv run soundcontroller watch
```

### Arayüz

- **Tepsi simgesine tıklama:** Flyout'u açar/kapatır.
- **Flyout sekmeleri:** Ana Ses Çıkışı, Ana Ses Girişi, Uygulamalar. Uygulama kartlarından
  çıkış cihazı seçilebilir, ses/mute ayarlanabilir ve "Sıfırla" ile sistem varsayılanına dönülür.
- **Tepsi menüsü → Ayarlar:** Cihaz gizleme, takma ad, favori, fiziksel/sanal tür düzeltmesi;
  profil ve kural editörü; kısayol atama; teşhis/log ekranı.
- **Tepsi menüsü → Profiller:** Kayıtlı profili tek tıkla uygular.

### Global kısayollar

Kısayollar **Ayarlar → Kısayollar** sekmesinden atanır. Biçim: `Ctrl+Alt+F11`, `Ctrl+Shift+M`,
`Win+Alt+Q`. Değiştirici tuş (Ctrl/Alt/Shift/Win) zorunludur. Varsayılanlar:

| Eylem | Varsayılan |
| :--- | :--- |
| Çıkış cihazını sırayla değiştir | `Ctrl+Alt+F11` |
| Çıkışı sessize al/aç | `Ctrl+Alt+F10` |
| Mikrofonu sessize al/aç | `Ctrl+Alt+F9` |

Çıkış döngüsü, favori olarak işaretlenen çıkış aygıtlarını sırayla gezer. Favori yoksa tüm
görünür çıkış aygıtları kullanılır.

### Otomatik kurallar

- **Uygulama açıldığında:** eşleşen uygulama (süreç adı, pencere adı veya exe yolu) yeni bir
  ses oturumu açtığında belirtilen çıkışa yönlendirilir. Hedef "Sistem Varsayılanı" ise
  kalıcı yönlendirme temizlenir.
- **Cihaz bağlandığında:** eşleşen cihaz aktif olduğunda varsayılan çıkış yapılır.

### Profiller

"Profiller → Mevcut Durumdan Kaydet" o anki varsayılan çıkış/giriş aygıtlarını, tüm aktif cihaz
ses seviyelerini ve mevcut uygulama yönlendirmelerini tek profilde toplar. Profil uygulanırken
tek tek başarısız olan adımlar uyarı olarak listelenir, kalan adımlar uygulanmaya devam eder.

## 9. Test ve Derleme

```powershell
# Lint, tip kontrolü ve testler
uv run ruff check src tests scripts
uv run ruff format --check src tests scripts
uv run mypy src
uv run pytest -q

# Tek dosya .exe (PyInstaller'ı gerekirse otomatik ekler)
build.bat

# Klasör çıktısı (daha hızlı açılış)
build.bat --onedir
```

> [!NOTE]
> Entegrasyon testi (`tests/integration/test_windows_smoke.py`) gerçek Windows ses altyapısını
> kullanır; varsayılan iletişim cihazını geçici olarak değiştirip test sonunda geri yükler.
> Per-app yönlendirme desteklenmeyen Windows derlemelerinde uygulama anlamlı hata gösterir ve
> Windows'un uygulama bazlı ses ayarları sayfası Ayarlar → Teşhis ekranından açılabilir.

## 10. Bilinen Sınırlar

- Per-app yönlendirme belgelenmemiş `Windows.Media.Internal.AudioPolicyConfig` arayüzüne
  dayanır; ileride bir Windows güncellemesi vtable düzenini değiştirirse `router_adapter.py`
  içindeki sürüm adaptörünün güncellenmesi gerekir.
- Uygulama oturumları şu an her ses oturumu için ayrı kart gösterir; aynı uygulamanın çoklu
  oturumlarını tek karta indiren gruplama opsiyonu `group_app_sessions` ayarı olarak korunmuştur
  ancak arayüzde henüz birleştirme uygulanmaz.
- Yönetici gerektiren korumalı süreçlere (bazı anti-cheat/UWP uygulamaları) yönlendirme
  Windows tarafından reddedilebilir; bu durumda hata bildirilir.
