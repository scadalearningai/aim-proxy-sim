# AVEVA AIM + Reverse Proxy + PI Web API Simulator

Simulator lokal yang merepresentasikan alur autentikasi **Grafana → Reverse Proxy → AVEVA AIM (Token Provider) → PI Web API**:

- **`aim-sim`** (`:8443`): Simulator OAuth 2.0 / OIDC (AVEVA AIM) yang menerbitkan JWT **RS256** lewat `POST /connect/token` (`client_credentials`) dan menyediakan JWKS di `/.well-known/openid-configuration/jwks`.
- **`piwebapi_sim`** (`:8445`): Simulator AVEVA PI Web API yang memvalidasi Bearer JWT RS256 menggunakan JWKS dari `aim-sim` (serta mendukung Basic, Negotiate, dan HS256).
- **`pi-auth-proxy`** (`:8444`): Reverse proxy untuk Grafana yang otomatis mengambil, menyimpan di cache, dan me-refresh token dari `aim-sim` (proaktif sebelum kedaluwarsa maupun reaktif saat menerima `401`) sebelum meneruskan request ke `piwebapi_sim`.

## Menjalankan dengan Docker Compose

```bash
docker compose up --build
```

## Menjalankan di Portainer (Stacks)

Karena `docker-compose.yml` menggunakan `build:` lokal, pilih salah satu dari dua cara berikut di Portainer:

1. **Via Git Repository (Disarankan)**
   - Push folder project ini ke repository Git.
   - Di Portainer: **Stacks → Add stack → Repository**.
   - Masukkan URL repository dan Compose path `docker-compose.yml`, lalu klik **Deploy the stack**.

2. **Via Web Editor (Jika Tidak Menggunakan Git)**
   - Build image terlebih dahulu di host Docker tempat Portainer berjalan:
     ```bash
     docker compose build
     ```
   - Di Portainer: **Stacks → Add stack → Web editor**, tempel isi `docker-compose.yml` dengan menghapus baris `build: ...` (karena image `aim-sim:latest`, `piwebapi-sim:latest`, `pi-auth-proxy:latest` sudah tersedia lokal).
   - Klik **Deploy the stack**.

### Menghubungkan ke Container Grafana yang Sudah Berjalan

Karena container Grafana Anda sudah berjalan terpisah:
- Jika Grafana berjalan di host yang sama dengan port mapping standar, arahkan datasource PI Web API di Grafana ke:
  `http://host.docker.internal:8444/piwebapi`
- Atau jika ingin menggunakan nama service Docker (`http://pi-auth-proxy:8444/piwebapi`), hubungkan container Grafana ke network compose:
  ```bash
  docker network connect aim-proxy-sim_default <nama-container-grafana>
  ```
- Pada konfigurasi datasource Grafana, **tidak perlu** mengisi Basic/Bearer auth karena `pi-auth-proxy` akan menyisipkan `Authorization: Bearer <token>` dari `aim-sim` secara otomatis.

## Menjalankan Secara Lokal (Python)

1. **Terminal 1 — `aim-sim`**
   ```powershell
   cd aim-sim
   python -m venv .venv
   .venv\Scripts\activate
   pip install -e ".[dev]"
   aim-sim --port 8443
   ```

2. **Terminal 2 — `piwebapi_sim`**
   ```powershell
   cd piwebapi_sim
   .venv\Scripts\activate
   $env:PIWEBAPI_JWKS_URL="http://localhost:8443/.well-known/openid-configuration/jwks"
   $env:PIWEBAPI_JWT_ISSUER="http://localhost:8443"
   python -m piwebapi_sim --port 8445
   ```

3. **Terminal 3 — `pi-auth-proxy`**
   ```powershell
   cd pi-auth-proxy
   python -m venv .venv
   .venv\Scripts\activate
   pip install -e ".[dev]"
   pi-auth-proxy --port 8444
   ```

## Verifikasi Cepat

```bash
# Cek status token cache di reverse proxy
curl http://localhost:8444/proxy/status

# Ambil data PI Point lewat reverse proxy (tanpa auth header)
curl "http://localhost:8444/piwebapi/points?path=%5C%5CPISRV01%5Csinusoid"
```
