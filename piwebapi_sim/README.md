# PI Web API Simulator

Server lokal yang meniru **AVEVA PI Web API** (PI Data Archive + PI AF minimal). Gunanya untuk menguji klien
(script Python, n8n, aplikasi .NET, gateway SCADA/HMI/BI) tanpa PI Server sungguhan. Bentuk JSON, WebId,
link, format waktu dan error dibuat mirip aslinya, jadi klien cukup diarahkan ke URL simulator.

- Autentikasi: **Basic**, **Bearer** (token statis + JWT), **Negotiate** (Kerberos disimulasikan, termasuk
  handshake NTLM untuk klien Windows tanpa domain).
- Metode: GET, POST, PUT, PATCH, DELETE.
- Data: point dengan sinyal simulasi (sinus, ramp, random walk, step, digital, string) ditambah nilai tulisan
  klien, tersimpan di SQLite (tetap ada setelah restart).

## Menjalankan

```bash
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -e .

python -m piwebapi_sim --port 8443                 # HTTP
python -m piwebapi_sim --port 8443 --gen-cert      # HTTPS dengan sertifikat self-signed (data/cert.pem)
python -m piwebapi_sim --ssl-cert c.pem --ssl-key k.pem
```

Base URL: `http://localhost:8443/piwebapi` · Swagger: `http://localhost:8443/docs`

Docker:

```bash
docker build -t piwebapi-sim .
docker run -p 8443:8443 -v piwebapi-data:/app/data piwebapi-sim
```

## Konfigurasi (`config.yaml`)

| Kunci | Default | Arti |
|---|---|---|
| `server_name` / `af_server_name` | `PISRV01` / `AFSRV01` | Nama Data Archive dan AF server |
| `db_path` | `data/sim.db` | File SQLite |
| `seed_path` | `seed.yaml` | Point dan hierarki AF awal (dimuat saat DB kosong) |
| `auth.enabled_schemes` | `[basic, negotiate, bearer]` | Skema yang aktif |
| `auth.anonymous` | `false` | Izinkan request tanpa header Authorization |
| `auth.csrf_protection` | `false` | Jika `true`, request non-GET dengan Basic/Negotiate wajib membawa `X-Requested-With` |
| `auth.users` | `admin/admin` (read, write), `reader/reader` (read) | User Basic dan role |
| `auth.bearer.static_tokens` | `sim-static-token: admin` | Token statis → user |
| `auth.bearer.jwt_secret` / `jwt_audience` / `jwt_ttl_seconds` | | JWT HS256 dari `/simulator/token` |
| `auth.kerberos.default_user` | `SIM\simuser` | Identitas untuk token Kerberos |
| `auth.kerberos.reject_tokens` | `[]` | Token base64 yang sengaja ditolak (uji jalur gagal) |
| `auth.kerberos.ntlm_handshake` | `true` | Balas NTLM Type 1 dengan tantangan Type 2 |

Role `read` cukup untuk GET; POST/PUT/PATCH/DELETE butuh `write` (403 jika tidak).

## Contoh autentikasi

```bash
# Basic
curl -u admin:admin http://localhost:8443/piwebapi/dataservers

# Bearer statis
curl -H "Authorization: Bearer sim-static-token" "http://localhost:8443/piwebapi/points?path=%5C%5CPISRV01%5Csinusoid"

# Bearer JWT
curl -X POST -H "Content-Type: application/json" -d "{\"username\":\"admin\",\"password\":\"admin\"}" \
     http://localhost:8443/piwebapi/simulator/token

# Negotiate (Windows: curl memakai SSPI → NTLM; nama user Windows muncul di /system/userinfo)
curl --negotiate -u : http://localhost:8443/piwebapi/system/userinfo
```

Python:

```python
import requests
s = requests.Session()
s.auth = ("admin", "admin")                      # Basic
# from requests_negotiate_sspi import HttpNegotiateAuth; s.auth = HttpNegotiateAuth()   # Windows Negotiate
p = s.get("http://localhost:8443/piwebapi/points", params={"path": r"\\PISRV01\sinusoid"}).json()
print(s.get(p["Links"]["Value"]).json())
s.post(f"http://localhost:8443/piwebapi/streams/{p['WebId']}/value", json={"Value": 12.3})
```

n8n (HTTP Request node): Authentication → *Generic Credential Type* → *Basic Auth* (admin/admin) atau
*Header Auth* (`Authorization: Bearer sim-static-token`). URL `http://<host>:8443/piwebapi/...`.

.NET:

```csharp
var http = new HttpClient(new HttpClientHandler { UseDefaultCredentials = true });   // Negotiate/NTLM
var json = await http.GetStringAsync("http://localhost:8443/piwebapi/system/userinfo");
```

## Menjelajah lewat browser

Buka `http://localhost:8443/piwebapi` di browser dan login (mis. `admin`/`admin`). Seperti PI Web API asli,
browser (header `Accept: text/html`) mendapat JSON yang diformat rapi dengan **setiap link bisa diklik**, jadi
Anda bisa menelusuri DataServers → Points → RecordedData, atau AssetServers → Databases → Elements → Attributes.
Klien program (Python, n8n, .NET; `Accept: */*` atau `application/json`) tetap menerima JSON biasa.

## Endpoint (semua di bawah `/piwebapi`)

| Area | Endpoint |
|---|---|
| Root/System | `GET /`, `/system`, `/system/versions`, `/system/userinfo` |
| Data Archive | `GET /dataservers[?path=]`, `/dataservers/{webId}`, `/dataservers/{webId}/points` (`nameFilter`, `startIndex`, `maxCount`), `POST /dataservers/{webId}/points` |
| Points | `GET /points?path=`, `/points/multiple?path=&path=`, `/points/{webId}`, `/points/{webId}/attributes`; `PATCH`/`PUT`/`DELETE /points/{webId}` |
| Streams | `GET /streams/{webId}/value[?time=]`, `/end`, `/recorded`, `/interpolated`, `/plot`, `/summary`; `POST /streams/{webId}/value`, `/recorded` (`updateOption`); `DELETE /streams/{webId}/recorded?startTime&endTime` |
| StreamSets | `GET /streamsets/value`, `/end`, `/recorded`, `/interpolated` (`webId` berulang); `POST /streamsets/value` |
| AF | `/assetservers[?path=]`, `/assetservers/{webId}/assetdatabases`, `/assetdatabases[?path=]`, `/assetdatabases/{webId}/elements`, `/elements[?path=]`, `/elements/multiple`, `/elements/{webId}`, `/elements/{webId}/elements`, `/elements/{webId}/attributes` (`searchFullHierarchy`), `/attributes[?path=]`, `/attributes/multiple`, `/attributes/{webId}`, `/attributes/{webId}/attributes`, `GET`/`PUT /attributes/{webId}/value` (+ POST/PATCH/DELETE) |
| Batch | `POST /batch` (`ParentIds`, `Parameters` `$.id.Content.Field`, `{0}`) |
| Simulator | `POST /simulator/token`, `POST /simulator/reset` |

Parameter umum: `selectedFields` (`Items.Name;Items.WebId`), `webIdType=PathOnly`.
Waktu: `*`, `*-1d`, `t`, `y`, `t+8h`, ISO 8601. Interval: `30s`, `5m`, `1h`, `1d`.

## Path dan WebId

- Point: `\\PISRV01\sinusoid` · Element: `\\AFSRV01\Plant\Area1\Pump01` · Attribute: `\\AFSRV01\Plant\Area1\Pump01|Flow|Setpoint`.
- Path tidak membedakan huruf besar/kecil dan boleh di-URL-encode.
- WebId Full (`F1DP…`) memuat UUID objek, jadi tetap valid setelah rename atau restart.
- WebId Path-Only (`P1DP…`, `P1AbE…`) bisa dibuat sendiri oleh klien: `P1` + marker + base64url(path UPPERCASE tanpa `\\` di depan).
- Attribute PI Point mendukung ConfigString `\\%Server%\%Element%.Speed;ReadOnly=True`, akhiran `?pointid`,
  dan substitusi `%Server%`, `%Element%`, `%..\Element%`, `%Attribute%`, `%..|Attribute%`, `%Database%`.
  Dengan `?pointid` (mis. `\\PISRV01\ramp1?3`) attribute tetap menemukan point-nya walau tag di-rename.
- Nama point tidak boleh mengandung `\ * ? ; { } [ ] | ' "` atau backtick; nama element/attribute tidak boleh
  mengandung `\ | * ? ; { } [ ]` (400).

## Data awal (`seed.yaml`)

Data server `\\PISRV01` berisi 29 point: tag demo `sinusoid`, `cdt158`, `ramp1`, `step1`, `pump_status`,
`batch_id`, serta tag per peralatan bernama `<Element>.<Attribute>` (mis. `Compressor02.DischargePressure`).

Hierarki AF `\\AFSRV01\Plant`:

```
Plant
├── Area1  (Storage and transfer)
│   ├── Pump01           Flow (→ ramp1, child Setpoint), Status, Speed (read-only), Manufacturer, RatedPower
│   ├── Tank01           Level (child HighLimit, LowLimit), Temperature, Capacity, Material
│   └── Valve01          Position, Mode (Manual/Auto), Size, Manufacturer
├── Area2  (Utilities)
│   ├── Pump02           Flow, Speed (read-only), Status, Manufacturer, RatedPower
│   ├── Compressor02     DischargePressure (child Setpoint), Temperature, Power, Status, Manufacturer, RatedPower
│   └── HeatExchanger02  InletTemperature, OutletTemperature, HeatTransferArea, Type
└── Area3  (Steam generation)
    ├── Pump03           Flow, Speed (read-only), Status, Manufacturer, RatedPower
    ├── Boiler03         SteamPressure (child HighLimit), SteamFlow, DrumLevel, Status (Off/Standby/Firing), Capacity
    └── FlowMeter03      Flow, Totalizer, Type
```

Attribute PI Point peralatan baru memakai ConfigString `\\%Server%\%Element%.<Attribute>`; attribute lain bernilai statis.
`POST /simulator/reset` mengembalikan semua ke data awal (juga dipakai untuk memuat `seed.yaml` yang sudah diubah).

## Perbedaan dengan PI Web API asli

- `t` / `y` dihitung pada tengah malam **UTC**, bukan zona waktu server.
- Kerberos/NTLM **tidak divalidasi**: token Kerberos apa pun diterima sebagai `kerberos.default_user`; NTLM memakai
  nama user dari pesan Type 3.
- Summary dihitung *event-weighted*; `Total` = rata-rata × durasi (hari).
- `updateOption=Insert` berperilaku seperti upsert (tidak menyimpan nilai ganda di timestamp yang sama).
- `DELETE /streams/{webId}/recorded` hanya ada di simulator.
- Mengubah `PointType` lewat PATCH/PUT memberi point generator baru yang sesuai tipe (bisa diatur dengan
  `Generator`/`DigitalStates` di body yang sama) dan **menghapus nilai yang pernah ditulis**.
- `POST /simulator/token` menerima `expires_in` 1 detik s.d. 1 tahun, dan menolak (400) bila skema Bearer dimatikan.
- Format marker WebId Path-Only belum dicocokkan dengan dokumen resmi "Web ID 2.0 Specification".
- Pada rentang sangat panjang (>150000 nilai), statistik `summary` selain `Count` dihitung dari sampel merata; `Count` tetap tepat. `plot` selalu mencakup setiap bucket.
- Server tidak mengirim token mutual-auth Negotiate pada respons 200 (token palsu akan ditolak `requests-kerberos`).

## Pengembangan

```bash
pip install -e ".[dev]"
pytest
```
