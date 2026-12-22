# Ringkasan Sesi & Konteks Proyek (`aim-proxy-sim`)

Dokumen ini merangkum arsitektur, keputusan desain, konfigurasi Portainer/Grafana, dan perbaikan yang sudah dilakukan agar dapat langsung dijadikan referensi saat membuka sesi baru.

---

## 1. Arsitektur & Komponen

Ekosistem simulator ini merepresentasikan alur autentikasi **Grafana → Reverse Proxy → AVEVA AIM (Token Provider) → PI Web API**:

| Komponen | Port | Fungsi Utama | Lokasi |
|---|---:|---|---|
| **`aim-sim`** | `8443` | Simulator OAuth 2.0 / OIDC (AVEVA AIM) dengan penandatanganan JWT **RS256** (RSA-2048 ephemeral), discovery, & JWKS | `aim-sim/` |
| **`pi-auth-proxy`** | `8444` | Reverse proxy tanpa auth untuk Grafana; mengambil, meng-cache, & me-refresh token otomatis dari `aim-sim` sebelum diteruskan ke `piwebapi-sim` | `pi-auth-proxy/` |
| **`piwebapi-sim`** | `8445` | Simulator AVEVA PI Web API (Data Archive + AF), diperbarui dengan validasi **RS256 + JWKS**, `/streamsets/plot`, dan normalisasi slash di `/batch` | `piwebapi_sim/` |

### Alur Autentikasi & Refresh Token

```mermaid
sequenceDiagram
    autonumber
    participant G as Grafana
    participant P as pi-auth-proxy (:8444)
    participant TM as TokenManager (Cache + Lock)
    participant A as aim-sim (:8443)
    participant PI as piwebapi-sim (:8445)

    G->>P: Request /piwebapi/... (tanpa Auth)
    P->>P: Hapus Auth bawaan & normalisasi path (// -> /)
    P->>TM: get_token()
    alt Token belum ada / mendekati expired
        TM->>TM: Kunci asyncio.Lock (single-flight)
        TM->>A: POST /connect/token (client_credentials)
        A-->>TM: 200 OK {access_token (RS256), expires_in}
    end
    P->>PI: Forward request + Authorization: Bearer <token>
    opt Cache JWKS kosong / expired / kid baru
        PI->>A: GET /.well-known/openid-configuration/jwks
        A-->>PI: 200 OK {keys: [RSA Public JWK]}
    end
    alt Upstream balas 401
        PI-->>P: 401 Unauthorized
        P->>TM: get_token(force_refresh=True)
        TM->>A: POST /connect/token
        P->>PI: Retry 1x + Bearer <new_token>
    end
    PI-->>P: 200 OK / 207 Multi-Status
    P-->>G: Response ke Grafana
```

---

## 2. Perubahan & Perbaikan yang Sudah Dilakukan

1. **Pembuatan `aim-sim/`**:
   - Endpoint: `GET /health`, `GET /.well-known/openid-configuration`, `GET /.well-known/openid-configuration/jwks`, `GET /jwks.json`, `POST /connect/token` (`client_credentials` via form body atau `Basic` auth), `POST /simulator/rotate-key`.
   - Client default di `aim-sim/config.yaml`:
     - `grafana-proxy` (`roles: [read, write]`, `subject: AIM\grafana-proxy`)
     - `grafana-reader` (`roles: [read]`, `subject: AIM\grafana-reader`)
2. **Pembuatan `pi-auth-proxy/`**:
   - `TokenManager` (`token_manager.py`): cache token di memori, `asyncio.Lock` (*single-flight*), proactive refresh (`refresh_margin_seconds`, default `15s` dengan clamp `<= 20%` dari `expires_in`), dan reactive refresh pada `401`.
   - Endpoint observabilitas: `GET /proxy/health` dan `GET /proxy/status`.
   - Normalisasi double slash (`//` → `/`) pada path yang diteruskan.
3. **Pembaruan `piwebapi_sim/`**:
   - `config.py` & `auth.py`: dukungan validasi JWT `RS256` via `jwks_url` & `jwt_issuer` (dengan `_JWKS_CACHE` + auto-refresh jika `kid` baru), serta env override `PIWEBAPI_JWKS_URL`, `PIWEBAPI_JWT_ISSUER`, `PIWEBAPI_JWT_AUDIENCE`.
   - `routers/batch.py`: normalisasi `//` → `/` pada `Resource` sub-request `/batch` dan logging `WARNING` jika ada sub-request berstatus `>= 400`.
   - `routers/streamsets.py`: penambahan `GET /piwebapi/streamsets/plot` (dibutuhkan oleh plugin Grafana saat mengambil data grafik).
4. **Orkestrasi Portainer & Git**:
   - `docker-compose.yml` (tanpa service Grafana karena container Grafana sudah berjalan terpisah; memakai `build:` lokal tanpa `image:` agar *Pull and redeploy* Portainer tidak menarik dari Docker Hub).
   - `stack.env`: daftar environment variable untuk deployment Portainer via Git Repository.
   - `piwebapi_sim/.git` telah dihapus sehingga seluruh workspace dikelola dalam satu repository Git: `https://github.com/scadalearningai/aim-proxy-sim.git` (branch `main`).
   - **Catatan Git di Windows**: jika `git push` mengalami `getaddrinfo() thread failed to start`, gunakan `git -c http.sslBackend=schannel push`.

---

## 3. Konfigurasi Portainer & Grafana

- **Portainer Stack**: Deploy via **Repository** (`https://github.com/scadalearningai/aim-proxy-sim.git`, branch `refs/heads/main`, compose path `docker-compose.yml`).
- **Network Grafana**: Sambungkan container Grafana yang sudah berjalan ke network `aim-proxy-sim_default` di Portainer.
- **Grafana Data Source (OSIsoft PI Web API Plugin)**:
  - **URL**: `http://pi-auth-proxy:8444/piwebapi`
  - **Access**: `Server (Proxy)`
  - **Auth**: Semua opsi auth dimatikan / dikosongkan.
  - **Data Archive**: `PISRV01` (contoh tag: `sinusoid`, `cdt158`, `ramp1`, `Pump01.Flow`)
  - **AF Server**: `AFSRV01` | **AF Database**: `Plant` (contoh element: `Area1\Pump01`)

---

## 4. Catatan Multi-User & Pengembangan Lanjutan

- **Banyak user membuka Grafana bersamaan**: Sudah didukung (aman secara konkuren dengan `asyncio.Lock`), namun seluruh request tercatat sebagai satu service account (`AIM\grafana-proxy`).
- **Banyak aplikasi client berbeda**: Client yang mendukung OAuth2 bisa meminta token langsung ke `aim-sim` (`client_id` berbeda) dan mengakses `piwebapi-sim`, atau menjalankan instance `pi-auth-proxy` terpisah per role.
- **Per-user RBAC di PI Web API**: Belum didukung pada pola `client_credentials` saat ini; jika dibutuhkan nanti, perlu dikembangkan ke pola *Forward OAuth Identity / On-Behalf-Of (OBO)* atau cache token per-user.
- **Catatan Log `piwebapi-sim`**: Request langsung dari host (`192.168.64.1`) lewat browser akan memunculkan pola normal `401 -> 401 -> 200 OK` karena handshake Negotiate/NTLM 3-langkah.
