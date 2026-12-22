# AVEVA PI Web API Simulator — Rencana

## Context
Klien yang perlu diuji (script Python, n8n, aplikasi .NET, gateway SCADA/HMI/BI) membutuhkan server yang perilakunya seperti AVEVA PI Web API, tanpa harus ada PI Server/AF sungguhan. Simulator harus mendukung autentikasi Basic, Kerberos (simulasi) dan Bearer, serta metode GET/POST/PUT/DELETE (ditambah PATCH, yang dipakai API aslinya). Hasil yang diharapkan: klien bisa diarahkan ke simulator **tanpa mengubah kode**, karena bentuk JSON, WebId, link, format waktu dan error dibuat semirip mungkin dengan aslinya.

Keputusan user: **Python + FastAPI**, **Kerberos disimulasikan** (tanpa domain AD), **data disimpan di SQLite**.
Folder proyek saat ini masih kosong dan bukan repo git.

## Approaches (dipilih: A)
- **A. Python + FastAPI + SQLite** (dipilih): paling cepat dibuat dan diubah, Swagger otomatis, mudah dijalankan via pip atau Docker.
- B. .NET 8 ASP.NET Core: satu .exe dan bisa ditingkatkan ke Kerberos asli, tapi boilerplate lebih banyak. Ditolak karena Kerberos asli tidak dibutuhkan.

## Struktur proyek
```
piwebapi_sim/
  pyproject.toml  README.md  Dockerfile  config.yaml  seed.yaml
  src/piwebapi_sim/
    __main__.py      # CLI: host/port/--ssl-cert/--config
    app.py           # FastAPI factory, middleware, router mounting, prefix /piwebapi
    config.py        # load config.yaml (pydantic-settings)
    auth.py          # Basic / Negotiate(sim) / Bearer dependency + 401 challenge
    webid.py         # WebId generator/decoder (prefix F1DP point, F1RD dataserver, F1RS assetserver, F1RD db, F1Em element, F1Ab attribute)
    pitime.py        # parser waktu PI: "*", "*-1h", "t", "y", "t+8h", ISO 8601, durasi "1d/2h/30m/10s"
    db.py            # SQLite (sqlite3) : points, attributes, elements, values
    generators.py    # sinyal deterministik per point: sine, ramp, random-walk(seeded), step, digital
    errors.py        # format error PI: {"Errors": ["..."]} + status code
    models.py        # pydantic: TimedValue, Point, Items[...] , Links
    routers/ root.py system.py dataservers.py points.py streams.py streamsets.py
             assetservers.py assetdatabases.py elements.py attributes.py batch.py
  tests/  (pytest + httpx/TestClient)
```

## Endpoint (semua di bawah `/piwebapi`)
| Area | Endpoint |
|---|---|
| Root/System | `GET /`, `GET /system`, `GET /system/versions`, `GET /system/userinfo` (identitas dari auth) |
| Data Archive | `GET /dataservers`, `GET /dataservers/{webId}`, `GET /dataservers?path=`, `GET /dataservers/{webId}/points` (nameFilter, startIndex, maxCount), `POST /dataservers/{webId}/points` |
| Points | `GET /points/{webId}`, `GET /points?path=\\SERVER\tag`, `PATCH`/`PUT /points/{webId}`, `DELETE /points/{webId}` |
| Streams | `GET /streams/{webId}/value` / `recorded` / `interpolated` / `plot` / `summary` / `end`; `POST /streams/{webId}/value`; `POST /streams/{webId}/recorded` (`updateOption=Replace/Insert/NoReplace/Remove`, `bufferOption`); `DELETE /streams/{webId}/recorded?startTime&endTime` (khusus simulator) |
| StreamSets | `GET /streamsets/value?webId=..&webId=..`, `GET /streamsets/recorded`, `GET /streamsets/interpolated`, `POST /streamsets/value` |
| AF (minimal) | `GET /assetservers`, `/assetservers/{webId}/assetdatabases`, `/assetdatabases/{webId}/elements`, `/elements/{webId}`, `/elements/{webId}/elements`, `/elements/{webId}/attributes`, `/attributes/{webId}`, `GET`/`PUT /attributes/{webId}/value`, `POST /elements/{webId}/attributes`, `DELETE /elements|attributes/{webId}` |
| Batch | `POST /batch` (sub-request, termasuk `ParentIds` dan substitusi `{0}` sederhana) |
| Utilitas sim | `POST /simulator/token` (buat Bearer JWT), `POST /simulator/reset` (kembali ke seed) |

Query parameter umum: `selectedFields` (filter field), `startIndex`/`maxCount`, `webIdType` (diterima, diabaikan). Respons koleksi berupa `{"Links":{...},"Items":[...]}`, setiap objek punya `WebId`, `Id`, `Name`, `Path`, `Links.Self`. Nilai waktu berbentuk `{"Timestamp","Value","UnitsAbbreviation","Good","Questionable","Substituted","Annotated"}`.

## Autentikasi (`auth.py`, diatur di `config.yaml`)
- **Basic**: daftar `users: [{username, password, roles: [read|write]}]`.
- **Bearer**: token statis dari config, ditambah JWT HS256 (secret di config, cek `exp`/`aud`) yang dibuat lewat `/simulator/token`.
- **Kerberos (simulasi)**: request tanpa auth mendapat `401` dengan `WWW-Authenticate: Negotiate`. Header `Authorization: Negotiate <base64>` diterima selama token bisa di-decode base64 dan tidak kosong (token Kerberos/SPNEGO maupun NTLM fallback dari Windows SSPI). Identitasnya diambil dari `kerberos.default_user`. Opsi `reject_tokens` tersedia untuk menguji jalur gagal. Server membalas `WWW-Authenticate: Negotiate <token-dummy>` pada respons 200 (mutual auth).
- `enabled_schemes` per skema, opsi `anonymous: true`, dan role `read` vs `write` (403 untuk tulis tanpa izin).
- Opsi `csrf_protection` (default off): jika on, request non-GET dengan Basic/Negotiate wajib membawa `X-Requested-With`, seperti PI Web API asli.
- Header 401 menampilkan semua skema yang aktif, sama seperti PI Web API.

## Data
- `seed.yaml` mendefinisikan data server (mis. `PISRV01`), point (nama, tipe Float32/Int32/Digital/String, satuan, generator + parameter), dan hierarki AF (elemen, atribut PI Point/statis).
- Nilai *recorded* = hasil generator deterministik pada interval per point **digabung** dengan nilai tulisan klien dari tabel `values` di SQLite (tulisan menimpa nilai generator pada timestamp yang sama; `Remove` menyembunyikannya). Tidak butuh background thread, dan hasilnya konsisten setelah restart.
- `interpolated` dan `plot` dihitung dari *recorded*; `summary` menghitung Average/Min/Max/Count/Total/StdDev/Range.
- File DB di `./data/sim.db` (bisa diubah).

## Runtime
- `pip install -e .` lalu `python -m piwebapi_sim --port 8443 [--ssl-cert cert.pem --ssl-key key.pem]`. HTTPS opsional dengan sertifikat self-signed (dibuat lewat flag `--gen-cert`).
- Swagger tersedia di `/docs`. Dockerfile disertakan.

## Langkah eksekusi
1. Tulis design doc `docs/superpowers/specs/2026-12-18-piwebapi-sim-design.md` (isi rencana ini), lalu buat implementation plan memakai skill writing-plans.
2. Scaffold pyproject, config, app factory, error handler.
3. `pitime.py` dan `webid.py`, dengan unit test lebih dulu (TDD).
4. `auth.py` dan test untuk ketiga skema plus 401/403/CSRF.
5. `db.py`, `generators.py`, loader seed.
6. Router: dataservers dan points, lalu streams dan streamsets, lalu AF, lalu batch.
7. Endpoint simulator, CLI, Dockerfile, README (contoh curl/Python/n8n/.NET).

## Verifikasi
- `pytest` untuk unit test (parser waktu, WebId, auth) dan integration test tiap endpoint via TestClient.
- Jalankan server, lalu:
  - `curl -u admin:admin http://localhost:8443/piwebapi/dataservers`
  - `curl -H "Authorization: Bearer <token dari /simulator/token>" .../points?path=\\PISRV01\sinusoid`
  - `curl --negotiate -u : ...` dan `curl -H "Authorization: Negotiate YIIB..." ...` → 200; tanpa header → 401 dengan 3 challenge.
  - POST nilai lalu GET `/recorded` (nilai muncul), restart server, nilai masih ada.
  - DELETE point lalu GET → 404 dengan format `{"Errors":[...]}`.
- Smoke test klien: script Python `requests` (Basic dan `requests-negotiate-sspi` di Windows), n8n HTTP Request node, .NET `HttpClient` dengan `UseDefaultCredentials=true`.

## Tambahan (2026-12-18): dukungan path
- **Lookup banyak path**: `GET /points/multiple`, `/attributes/multiple`, `/elements/multiple` (`path=` atau `webId=` berulang). Respons per item `{Identifier, IdentifierType, Object, Exception}`.
- **WebId Path-Only (WebId 2.0)**: awalan `P1` + marker tipe + base64url(path UPPERCASE tanpa `\\` di depan). Diterima di semua endpoint; dikeluarkan bila `webIdType=PathOnly`.
- **Attribute bersarang**: `Pump01|Flow|Setpoint`, endpoint `/attributes/{webId}/attributes`, `searchFullHierarchy=true`.
- **ConfigString lengkap**: opsi setelah `;` (`ReadOnly=True` menolak penulisan), akhiran `?pointid`, substitusi `%Server%`, `%Element%`, `%..\Element%`, `%Attribute%`, `%..|Attribute%`, `%Database%`; referensi tanpa server memakai data server default; referensi yang tidak ditemukan boleh dibuat, pembacaan nilainya → 404.
- Koreksi: prefix WebId data server adalah `F1DS` (bukan `F1RD`, yang merupakan asset database); attribute `F1AbE`.
