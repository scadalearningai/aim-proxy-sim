# PI Web API Simulator Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A local HTTP(S) server that mimics AVEVA PI Web API (Data Archive + minimal AF) so Python, n8n, .NET and SCADA/BI clients can be pointed at it unchanged, with Basic, simulated Kerberos/Negotiate and Bearer auth and GET/POST/PUT/PATCH/DELETE.

**Architecture:** FastAPI app factory (`create_app`) with one auth dependency applied to all `/piwebapi` routers. A single generic SQLite object table (`objects`) holds data servers, points, AF servers/databases/elements/attributes; a `values` table holds client-written values. Recorded data = deterministic generator samples merged with stored values at read time (no background thread).

**Tech Stack:** Python ≥3.10, FastAPI ≥0.110, uvicorn[standard], PyYAML, PyJWT, cryptography; pytest + httpx for tests. sqlite3 from stdlib.

**Spec:** `docs/superpowers/specs/2026-12-18-piwebapi-sim-design.md`

## Global Constraints

- All API routes live under prefix `/piwebapi`; utility routes under `/piwebapi/simulator`.
- Error body is always `{"Errors": ["<message>", ...]}` — never FastAPI's `{"detail": ...}`.
- All timestamps are UTC, serialized as `YYYY-MM-DDTHH:MM:SSZ` (fraction only when non-zero, e.g. `...:05.25Z`). `t`/`y` mean UTC midnight (documented in README as a simulator difference).
- Object paths are case-insensitive: data server `\\PISRV01`, point `\\PISRV01\sinusoid`, AF server `\\AFSRV01`, database `\\AFSRV01\Plant`, element `\\AFSRV01\Plant\Area1\Pump01`, attribute `\\AFSRV01\Plant\Area1\Pump01|Flow`.
- WebId = kind prefix + base64url(no padding) of the object's UUID bytes (22 chars) + base64url(no padding) of the UPPERCASE path. Prefixes: dataserver `F1DS`, point `F1DP`, assetserver `F1RS`, assetdatabase `F1RD`, element `F1Em`, attribute `F1AbE`. (Corrects the spec, which listed `F1RD` for data server.)
- Path-Only WebId (WebId 2.0) = `P1` + marker (`DS`, `DP`, `RS`, `RD`, `Em`, `AbE`) + base64url(no padding) of the UPPERCASE path with the leading `\\` removed, e.g. `\\PISRV01\sinusoid` → `P1DP` + b64url(`PISRV01\SINUSOID`). Accepted everywhere a WebId is accepted; emitted when the request has `webIdType=PathOnly`. Task 2 verifies these markers against AVEVA's "Web ID 2.0 Specification" doc before coding and adjusts this line if they differ.
- Attribute paths may nest: `\\AFSRV01\Plant\Area1\Pump01|Flow|Setpoint`.
- Collections: `{"Links": {...}, "Items": [...]}`; every object has `WebId`, `Id`, `Name`, `Path`, `Links.Self` (absolute URL from `request.base_url`).
- Status codes: create → 201 + `Location`; PATCH/PUT/DELETE → 204; value writes → 202 (207 on partial failure for multi-item writes); auth missing/invalid → 401; role/CSRF → 403; bad WebId/params → 400; unknown object → 404.
- Default users: `admin/admin` roles `[read, write]`, `reader/reader` roles `[read]`. Static bearer token `sim-static-token` → `admin`. Kerberos default user `SIM\simuser` roles `[read, write]`.
- Product strings: `ProductTitle` `"PI Web API 2023 SP1 (Simulator)"`, `ProductVersion` `"1.19.0.0"`, data server `ServerVersion` `"3.4.445.688"`, AF `ServerVersion` `"2.10.9.593"`.
- Project is not yet a git repo: Task 1 runs `git init`.

## Review Focus

1. Point path in query string with backslashes, URL-encoded and any case (`?path=%5C%5Cpisrv01%5CSINUSOID`) must resolve → test in Task 6.
2. `startTime` later than `endTime` → PI returns values in descending time order, not an empty list → test in Task 5.
3. Huge range with small interval (10 years @ 1 s) + `maxCount=1000` must return 1000 items fast, never materialize the full range → test in Task 5.
4. Value written without `Timestamp`, or with a future timestamp, is stored and returned by `/value`/`/recorded` (generator never produces future samples) → test in Task 7.
5. Malformed `Authorization` headers (`Basic !!!`, bare `Negotiate`, expired JWT, unknown scheme) → 401 with challenges, never 500 → test in Task 3.

---

### Task 1: Scaffold, config, errors, app factory, root/system endpoints

**Files:**
- Create: `pyproject.toml`, `.gitignore` (`data/`, `__pycache__/`, `*.egg-info`, `.venv/`), `config.yaml`
- Create: `src/piwebapi_sim/__init__.py`, `config.py`, `errors.py`, `app.py`, `links.py`, `routers/__init__.py`, `routers/system.py`
- Test: `tests/conftest.py`, `tests/test_system.py`

**Interfaces:**
- Produces:
  - `config.py`: pydantic models `UserConfig(username, password, roles: list[str])`, `BearerConfig(static_tokens: dict[str,str], jwt_secret: str = "change-me-sim-secret", jwt_audience: str = "piwebapi-sim", jwt_ttl_seconds: int = 3600)`, `KerberosConfig(default_user: str = "SIM\\simuser", roles: list[str] = ["read","write"], reject_tokens: list[str] = [], ntlm_handshake: bool = True)`, `AuthConfig(enabled_schemes: list[str] = ["basic","negotiate","bearer"], anonymous: bool = False, csrf_protection: bool = False, users, bearer, kerberos)`, `Settings(server_name="PISRV01", af_server_name="AFSRV01", db_path="data/sim.db", seed_path="seed.yaml", auth: AuthConfig)`; `load_settings(path: str | Path | None) -> Settings` (None or missing file → defaults incl. default users/token).
  - `errors.py`: `class PIError(Exception)` with `__init__(self, status: int, *messages: str, headers: list[tuple[str,str]] | None = None)`; `install_error_handlers(app)` mapping `PIError`, `RequestValidationError` (→400), Starlette `HTTPException` (404/405) to `{"Errors": [...]}`. Repeated headers (several `WWW-Authenticate`) must be emitted as separate header lines (`response.headers.append`).
  - `links.py`: `api_url(request, *parts: str, **query) -> str` → `"{base_url}piwebapi/{parts joined by /}?{query}"`.
  - `app.py`: `create_app(settings: Settings | None = None) -> FastAPI`; stores `app.state.settings`. Later tasks add `app.state.store` and routers here.
  - `routers/system.py`: `GET /piwebapi` → `{"Links": {"Self","AssetServers","DataServers","System"}}`; `GET /piwebapi/system` → `{"Links": {"Self","Versions","UserInfo"}, "ProductTitle", "ProductVersion"}`; `GET /piwebapi/system/versions` → `{"PI Web API": {"FullVersion": "1.19.0.0", "MajorMinorRevision": "1.19.0", "Build": "0"}}`.
  - `tests/conftest.py`: fixture `settings(tmp_path)` (db in tmp, seed `seed.yaml` from repo root once it exists), fixture `client(settings)` = `TestClient(create_app(settings), auth=("admin","admin"))`, fixture `anon_client` without auth.

- [ ] **Step 1:** `git init`, write `pyproject.toml` (package `piwebapi_sim`, src layout, deps above, `[project.scripts] piwebapi-sim = "piwebapi_sim.__main__:main"`, pytest `testpaths=["tests"]`), `.gitignore`, `config.yaml` with the default users/token from Global Constraints. Run `pip install -e .[dev]`.
- [ ] **Step 2: Write failing tests** in `tests/test_system.py`:
```python
def test_root_links(client):
    r = client.get("/piwebapi")
    assert r.status_code == 200
    assert r.json()["Links"]["DataServers"].endswith("/piwebapi/dataservers")

def test_system_product(client):
    j = client.get("/piwebapi/system").json()
    assert j["ProductTitle"] == "PI Web API 2023 SP1 (Simulator)"
    assert j["ProductVersion"] == "1.19.0.0"

def test_unknown_route_uses_pi_error_format(client):
    r = client.get("/piwebapi/nope")
    assert r.status_code == 404 and "Errors" in r.json()
```
- [ ] **Step 3:** Run `pytest tests/test_system.py -v` → FAIL (import error).
- [ ] **Step 4:** Implement the interfaces above.
- [ ] **Step 5:** Run `pytest -v` → PASS.
- [ ] **Step 6:** `git add -A && git commit -m "scaffold PI Web API simulator app"`

### Task 2: PI time parsing and WebId

**Files:**
- Create: `src/piwebapi_sim/pitime.py`, `src/piwebapi_sim/webid.py`
- Test: `tests/test_pitime.py`, `tests/test_webid.py`

**Interfaces:**
- Produces:
  - `parse_time(expr: str, now: datetime | None = None) -> datetime` (aware UTC). Grammar: base `*` | `t` | `y` | `today` | `yesterday` | ISO-8601 (naive → UTC; `Z`/offset honored), followed by optional `[+-]<interval>` terms (e.g. `*-1d`, `t+8h`, `*-1h-30m`). Raises `ValueError` on anything else.
  - `parse_interval(expr: str) -> timedelta`: `<number><unit>` with optional space; units `ms`, `s`/`sec`/`second(s)`, `m`/`min`/`minute(s)`, `h`/`hour(s)`, `d`/`day(s)`, `w`/`week(s)`; number may be decimal. Zero/negative/unknown → `ValueError`.
  - `format_time(dt: datetime) -> str` per Global Constraints.
  - `@dataclass(frozen=True) WebIdInfo(kind: str, uid: UUID | None, path: str)` (`uid is None` for Path-Only); `make_webid(kind: str, uid: UUID, path: str) -> str`; `make_path_webid(kind: str, path: str) -> str`; `parse_webid(webid: str) -> WebIdInfo` (handles `F1` and `P1`; returned `path` is UPPERCASE with leading `\\`; unknown prefix / bad base64 → `ValueError`). Constant `KINDS: dict[str, str]` kind→marker.
- Callers turn `ValueError` into `PIError(400, ...)`.

- [ ] **Step 1: Write failing tests:**
```python
NOW = datetime(2026, 12, 18, 10, 30, tzinfo=timezone.utc)

@pytest.mark.parametrize("expr,expected", [
    ("*", NOW), ("*-1d", NOW - timedelta(days=1)), ("*-1h-30m", NOW - timedelta(minutes=90)),
    ("t", datetime(2026,12,18,tzinfo=timezone.utc)), ("y", datetime(2026,12,17,tzinfo=timezone.utc)),
    ("t+8h", datetime(2026,12,18,8,tzinfo=timezone.utc)),
    ("2026-12-01T00:00:00Z", datetime(2026,12,1,tzinfo=timezone.utc)),
    ("2026-12-01T07:00:00+07:00", datetime(2026,12,1,tzinfo=timezone.utc)),
])
def test_parse_time(expr, expected): assert parse_time(expr, NOW) == expected

def test_parse_time_rejects_garbage():
    with pytest.raises(ValueError): parse_time("yesterday-ish", NOW)

@pytest.mark.parametrize("expr,sec", [("10s",10),("5m",300),("1h",3600),("1d",86400),("1.5 hours",5400),("500ms",0.5)])
def test_parse_interval(expr, sec): assert parse_interval(expr).total_seconds() == sec

def test_format_time():
    assert format_time(datetime(2026,12,18,8,0,5,250000,tzinfo=timezone.utc)) == "2026-12-18T08:00:05.25Z"
    assert format_time(datetime(2026,12,18,8,tzinfo=timezone.utc)) == "2026-12-18T08:00:00Z"

def test_webid_roundtrip():
    u = uuid4(); w = make_webid("point", u, "\\\\PISRV01\\sinusoid")
    assert w.startswith("F1DP")
    assert parse_webid(w) == WebIdInfo("point", u, "\\\\PISRV01\\SINUSOID")

def test_path_only_webid():
    w = make_path_webid("point", "\\\\PISRV01\\sinusoid")
    assert w == "P1DP" + base64.urlsafe_b64encode(b"PISRV01\\SINUSOID").rstrip(b"=").decode()
    assert parse_webid(w) == WebIdInfo("point", None, "\\\\PISRV01\\SINUSOID")
    a = make_path_webid("attribute", "\\\\AFSRV01\\Plant\\Area1\\Pump01|Flow|Setpoint")
    assert a.startswith("P1AbE") and parse_webid(a).path.endswith("|FLOW|SETPOINT")

def test_webid_bad():
    with pytest.raises(ValueError): parse_webid("XXnotawebid")
```
- [ ] **Step 2:** `pytest tests/test_pitime.py tests/test_webid.py -v` → FAIL.
- [ ] **Step 3:** Implement. WebId body split: first 22 chars = UUID, rest = path.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** `git commit -am "add PI time parser and WebId codec"` (after `git add` of new files).

### Task 3: Authentication — Basic, Bearer, Negotiate (Kerberos-sim), roles, CSRF

**Files:**
- Create: `src/piwebapi_sim/auth.py`, `src/piwebapi_sim/routers/simulator.py`
- Modify: `src/piwebapi_sim/app.py` (apply `Depends(require_principal)` to every `/piwebapi` router except `/piwebapi/simulator/token`), `routers/system.py` (add userinfo)
- Test: `tests/test_auth.py`

**Interfaces:**
- Consumes: `Settings`, `PIError`.
- Produces:
  - `@dataclass Principal(name: str, scheme: Literal["basic","bearer","negotiate","anonymous"], roles: set[str])`.
  - `async def require_principal(request: Request) -> Principal` — parses `Authorization`, stores result in `request.state.principal`, enforces: scheme enabled; non-GET/HEAD/OPTIONS needs role `write` (else 403 `"User '<name>' is not authorized to write."`); if `csrf_protection` and scheme in {basic, negotiate} and method is not safe and no `X-Requested-With` header → 403 `"Missing X-Requested-With header."`.
  - 401 response carries one `WWW-Authenticate` line per enabled scheme, in order: `Basic realm="PI Web API Simulator"`, `Negotiate`, `Bearer realm="PI Web API Simulator"`; body `{"Errors": ["Authorization has been denied for this request."]}`.
  - Bearer: static token lookup, else JWT HS256 decode with `jwt_secret`/`jwt_audience` (claims `sub`, `roles`, `exp`). Any decode error → 401.
  - Negotiate (Kerberos path, this task): token must be non-empty valid base64 and not in `reject_tokens`; non-NTLM token → `Principal(kerberos.default_user, "negotiate", set(kerberos.roles))`. NTLM tokens (base64 starting `TlRMTVNTUA`) are handled in Task 4; until then treat like Kerberos.
  - `anonymous: true` → missing header yields `Principal("Anonymous","anonymous",{"read","write"})`.
  - `POST /piwebapi/simulator/token` body `{"username","password","expires_in"?: int}` validated against Basic users → `{"access_token", "token_type": "Bearer", "expires_in"}`; bad creds → 401.
  - `GET /piwebapi/system/userinfo` → `{"IdentityType": "WindowsIdentity" if negotiate else "GenericIdentity", "Name", "IsAuthenticated": true, "SID": "S-1-5-21-0-0-0-1001", "ImpersonationLevel": "Impersonation"}`.

- [ ] **Step 1: Write failing tests** (all against `/piwebapi/system/userinfo` unless noted):
```python
def test_no_auth_401_with_three_challenges(anon_client):
    r = anon_client.get("/piwebapi")
    assert r.status_code == 401
    ch = r.headers.get_list("www-authenticate")
    assert ch == ['Basic realm="PI Web API Simulator"', "Negotiate", 'Bearer realm="PI Web API Simulator"']

def test_basic_ok(client): assert client.get("/piwebapi/system/userinfo").json()["Name"] == "admin"
def test_basic_wrong_password(anon_client): assert anon_client.get("/piwebapi", auth=("admin","x")).status_code == 401

def test_static_bearer(anon_client):
    r = anon_client.get("/piwebapi/system/userinfo", headers={"Authorization": "Bearer sim-static-token"})
    assert r.json()["Name"] == "admin"

def test_jwt_from_token_endpoint(anon_client):
    tok = anon_client.post("/piwebapi/simulator/token", json={"username":"reader","password":"reader"}).json()["access_token"]
    r = anon_client.get("/piwebapi/system/userinfo", headers={"Authorization": f"Bearer {tok}"})
    assert r.json()["Name"] == "reader"

def test_negotiate_kerberos_sim(anon_client):
    r = anon_client.get("/piwebapi/system/userinfo", headers={"Authorization": "Negotiate YIIBhgYGKwYBBQUCoIIBejCCAXY="})
    assert r.json() == {**r.json(), "Name": "SIM\\simuser", "IdentityType": "WindowsIdentity"}

@pytest.mark.parametrize("hdr", ["Basic !!!", "Negotiate", "Negotiate @@@", "Bearer not.a.jwt", "Digest abc", "Bearer " + EXPIRED_JWT])
def test_malformed_auth_is_401(anon_client, hdr):          # Review Focus 5
    assert anon_client.get("/piwebapi", headers={"Authorization": hdr}).status_code == 401

def test_reader_cannot_write(anon_client):
    r = anon_client.post("/piwebapi/simulator/reset", auth=("reader","reader"))
    assert r.status_code == 403

def test_csrf_required_when_enabled(settings):
    settings.auth.csrf_protection = True
    c = TestClient(create_app(settings), auth=("admin","admin"))
    assert c.post("/piwebapi/simulator/reset").status_code == 403
    assert c.post("/piwebapi/simulator/reset", headers={"X-Requested-With": "x"}).status_code == 204

def test_disabled_scheme(settings):
    settings.auth.enabled_schemes = ["bearer"]
    c = TestClient(create_app(settings))
    assert c.get("/piwebapi", auth=("admin","admin")).status_code == 401
```
`EXPIRED_JWT` = `jwt.encode({"sub":"admin","aud":"piwebapi-sim","exp":1}, "change-me-sim-secret", "HS256")`. `/simulator/reset` here is a stub returning 204; Task 11 gives it its body.
- [ ] **Step 2:** `pytest tests/test_auth.py -v` → FAIL.
- [ ] **Step 3:** Implement `auth.py`, token endpoint, userinfo, reset stub; wire dependency in `app.py`.
- [ ] **Step 4:** `pytest -v` → PASS (system tests still pass with Basic client).
- [ ] **Step 5:** Commit "add Basic/Bearer/Negotiate auth".

### Task 4: NTLM handshake inside Negotiate (Windows SSPI fallback)

Windows clients without a KDC (curl `--negotiate`, .NET `UseDefaultCredentials`, `requests-negotiate-sspi`) send NTLM inside Negotiate and expect a challenge round-trip.

**Files:**
- Create: `src/piwebapi_sim/ntlm.py`
- Modify: `src/piwebapi_sim/auth.py`
- Test: `tests/test_ntlm.py`

**Interfaces:**
- Produces:
  - `ntlm_message_type(token: bytes) -> int | None` (bytes 0..7 == `b"NTLMSSP\0"` → little-endian uint32 at offset 8, else None).
  - `build_ntlm_challenge(target: str = "SIM", computer: str = "PISIM") -> bytes` — valid Type 2: signature, type 2, TargetName secbuf (len, maxlen, offset as `<HHI`), flags `0xE2898215` (UNICODE|REQUEST_TARGET|NTLM|ALWAYS_SIGN|TARGET_TYPE_DOMAIN|EXTENDED_SESSIONSECURITY|TARGET_INFO|VERSION|128|KEY_EXCH|56), 8 random challenge bytes, 8 zero reserved bytes, TargetInfo secbuf, version `06 01 B1 1D 00 00 00 0F`; payload = target UTF-16LE then AV pairs (`MsvAvNbDomainName`=2 target, `MsvAvNbComputerName`=1 computer, `MsvAvDnsDomainName`=4 target, `MsvAvDnsComputerName`=3 computer, `MsvAvTimestamp`=7 current FILETIME, `MsvAvEOL`=0). Header length 56 bytes; payload offsets start at 56.
  - `parse_ntlm_authenticate(token: bytes) -> tuple[str, str]` (domain, user) from Type 3: DomainName secbuf at offset 28, UserName secbuf at offset 36, UTF-16LE.
- auth behavior when `kerberos.ntlm_handshake` is true: Type 1 → 401 with single header `WWW-Authenticate: Negotiate <b64 Type2>`; Type 3 → `Principal(f"{domain}\\{user}" or kerberos.default_user if user empty, "negotiate", kerberos.roles)`. When false, NTLM tokens are accepted like Kerberos.

- [ ] **Step 1: Write failing tests:**
```python
TYPE1 = base64.b64decode("TlRMTVNTUAABAAAAB4IIogAAAAAAAAAAAAAAAAAAAAAKAGFKAAAADw==")

def test_type1_gets_challenge(anon_client):
    r = anon_client.get("/piwebapi", headers={"Authorization": "Negotiate " + base64.b64encode(TYPE1).decode()})
    assert r.status_code == 401
    ch = r.headers["www-authenticate"]; assert ch.startswith("Negotiate ")
    assert ntlm_message_type(base64.b64decode(ch.split()[1])) == 2

def test_challenge_layout():
    m = build_ntlm_challenge()
    assert m[:8] == b"NTLMSSP\0" and struct.unpack_from("<I", m, 20)[0] == 0xE2898215
    tlen, _, toff = struct.unpack_from("<HHI", m, 40); assert toff + tlen == len(m)

def test_type3_user_becomes_principal(anon_client):
    r = anon_client.get("/piwebapi/system/userinfo", headers={"Authorization": "Negotiate " + make_type3("CORP", "budi")})
    assert r.json()["Name"] == "CORP\\budi"
```
`make_type3(domain, user)` is a test helper building a minimal 64-byte-header Type 3 with only Domain/User secbufs filled.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit "simulate NTLM handshake for Negotiate".

### Task 5: Store, seed, generators, stream data service

**Files:**
- Create: `src/piwebapi_sim/db.py`, `src/piwebapi_sim/seed.py`, `seed.yaml`, `src/piwebapi_sim/generators.py`, `src/piwebapi_sim/data.py`
- Modify: `app.py` (open `Store(settings.db_path)`, call `load_seed` when empty, put on `app.state.store`)
- Test: `tests/test_store.py`, `tests/test_data.py`

**Interfaces:**
- Produces:
  - `@dataclass Obj(id: UUID, kind: str, parent_id: UUID | None, name: str, path: str, description: str, props: dict)` with property `webid -> str`.
  - `class Store(db_path: str)` — sqlite3 `check_same_thread=False`, all access under a `threading.Lock`; tables `objects(id PK, kind, parent_id, name, path, path_upper UNIQUE, description, props JSON)` and `values(object_id, ts REAL, value JSON, good, questionable, substituted, annotated, removed, PK(object_id, ts))`. Methods: `is_empty() -> bool`, `create(kind, name, parent_id, props, description="") -> Obj` (path = parent path + `\` name, or `|name` for attributes — whose parent may be an element or another attribute — or `\\name` for servers; duplicate → `ValueError`), `get(uid) -> Obj | None`, `get_by_path(path) -> Obj | None` (case-insensitive), `children(parent_id, kind, name_filter="*", start_index=0, max_count=1000) -> list[Obj]` (`*`/`?` wildcards, case-insensitive, ordered by name), `update(uid, *, name=None, description=None, props=None) -> Obj` (props merged; rename rewrites descendant paths), `delete(uid)` (cascades children and values), `put_value(obj_id, ts, value, flags: dict, mode: str) -> None` with mode semantics `Replace` (upsert), `Insert` (upsert; real PI allows duplicates — documented simplification), `NoReplace` (skip if exists), `Remove` (row with `removed=1`), `stored_values(obj_id, start, end) -> list[StoredValue]`, `delete_values(obj_id, start, end) -> int`, `reset()`.
  - `seed.yaml` + `load_seed(store, seed_path, settings) -> None`: data server `PISRV01` with points `sinusoid` (Float32, `%`, sine amplitude 50 offset 50 period 86400, interval 60), `cdt158` (Float32, `degC`, random_walk base 60 amplitude 10 period 600, interval 30), `ramp1` (Float32, `m3/h`, ramp 0→100 period 3600, interval 60), `step1` (Int32, step values [0,25,50,75,100] period 900, interval 300), `pump_status` (Digital, states [Off, On], period 1800, interval 60), `batch_id` (String, step values ["B-001","B-002","B-003"] period 7200, interval 3600), `Pump01.Speed` (Float32, `rpm`, random_walk base 1450 amplitude 30 period 300, interval 10). Point props: `point_id` (int, 1..n, next = max+1), `point_type`, `units`, `descriptor`, `generator`, `interval_s`, `digital_states` (Digital only). AF: server `AFSRV01` → db `Plant` → element `Area1` → element `Pump01` with attributes `Flow` (PI Point `\\PISRV01\ramp1`) with child attribute `Setpoint` (static Double 50, `m3/h`), `Status` (PI Point `\\PISRV01\pump_status`), `Speed` (PI Point `\\%Server%\%Element%.Speed;ReadOnly=True`), `Manufacturer` (static String "Grundfos"), `RatedPower` (static Double 75, units `kW`). Attribute props: `type`, `units`, `data_reference` (`"PI Point"` or `""`), `config_string` (raw, as written), `value` (static).
  - `generators.py`: `generate(gen: dict, ts: datetime, seed_key: str) -> float | int | str` deterministic in (gen, ts, seed_key). `sine`: `offset + amplitude*sin(2π·t/period)`; `ramp`: linear `min→max` over `period` then wraps; `step`: `values[floor(t/period) % len]`; `digital`: index `floor(t/period) % len(states)`; `random_walk`: smooth value noise — hash(seed_key, k) → uniform[-1,1] at knots `k = floor(t/period)`, cosine-interpolated between knots, `base + amplitude*noise`. `t` = epoch seconds. `sample_times(start, end, interval_s, limit) -> list[datetime]` aligned to multiples of `interval_s`, ascending, at most `limit` items (computed arithmetically).
  - `data.py`: `@dataclass TimedValue(ts: datetime, value: Any, good=True, questionable=False, substituted=False, annotated=False)` with `to_json(units: str) -> dict` (`Timestamp`, `Value`, `UnitsAbbreviation`, `Good`, `Questionable`, `Substituted`, `Annotated`; Digital value as `{"Name", "Value", "IsSystem": false}`). Functions taking `(store, point: Obj, ...)`: `recorded(start, end, max_count=1000) -> list[TimedValue]` (generator samples clipped to `<= now` merged with stored values; stored wins on same ts; `removed` hides; if `start > end` result is descending), `current_value(now=None)`, `end_value()` (latest incl. future stored), `interpolated(start, end, interval: timedelta) -> list` (linear for Float/Int, previous for Digital/String; Int rounded), `plot(start, end, intervals: int) -> list` (per bucket: first, min, max, last, de-duplicated, sorted), `summary(start, end, types: list[str]) -> list[dict]` (`Total`, `Average`, `Minimum`, `Maximum`, `Range`, `StdDev`, `Count`, `PopulationStdDev`; time-weighted not required — event-weighted, documented), `write_values(point, items: list[dict], update_option="Replace") -> list[str]` (returns per-item errors; missing `Timestamp` → now; Digital accepts state name, index or `{"Name"/"Value"}`; type coercion error → message).

- [ ] **Step 1: Write failing tests** in `tests/test_store.py` and `tests/test_data.py`:
```python
def test_seed_paths(store):
    assert store.get_by_path("\\\\pisrv01\\SINUSOID").kind == "point"
    assert store.get_by_path("\\\\AFSRV01\\Plant\\Area1\\Pump01|Flow").props["config_string"] == "\\\\PISRV01\\ramp1"

def test_rename_moves_children(store):
    el = store.get_by_path("\\\\AFSRV01\\Plant\\Area1")
    store.update(el.id, name="AreaX")
    assert store.get_by_path("\\\\AFSRV01\\Plant\\AreaX\\Pump01|Flow") is not None

def test_delete_cascades(store):
    el = store.get_by_path("\\\\AFSRV01\\Plant\\Area1"); store.delete(el.id)
    assert store.get_by_path("\\\\AFSRV01\\Plant\\Area1\\Pump01") is None

def test_children_filter(store):
    ds = store.get_by_path("\\\\PISRV01")
    assert [o.name for o in store.children(ds.id, "point", "s*")] == ["sinusoid", "step1"]

def test_generator_deterministic():
    g = {"type": "random_walk", "base": 60, "amplitude": 10, "period": 600}
    assert generate(g, T0, "cdt158") == generate(g, T0, "cdt158")

def test_recorded_inside_range(store, sinusoid):
    vals = recorded(store, sinusoid, T0 - timedelta(hours=1), T0)
    assert len(vals) == 61 and vals[0].ts < vals[-1].ts

def test_recorded_reversed_range_is_descending(store, sinusoid):      # Review Focus 2
    vals = recorded(store, sinusoid, T0, T0 - timedelta(hours=1))
    assert len(vals) == 61 and vals[0].ts > vals[-1].ts

def test_recorded_huge_range_capped(store):                             # Review Focus 3
    p = store.create("point", "fast", ds_id, {"point_type": "Float32", "interval_s": 1, "generator": {"type":"sine","amplitude":1,"offset":0,"period":60}})
    t = time.perf_counter(); vals = recorded(store, p, T0 - timedelta(days=3650), T0, max_count=1000)
    assert len(vals) == 1000 and time.perf_counter() - t < 1.0

def test_stored_value_overrides_and_remove(store, sinusoid):
    write_values(store, sinusoid, [{"Timestamp": "2026-12-18T09:00:00Z", "Value": 123.0}])
    assert any(v.value == 123.0 for v in recorded(store, sinusoid, T9, T9))
    write_values(store, sinusoid, [{"Timestamp": "2026-12-18T09:00:00Z", "Value": 0}], "Remove")
    assert recorded(store, sinusoid, T9, T9) == []

def test_summary_average(store, step1):
    s = {i["Type"]: i["Value"]["Value"] for i in summary(store, step1, START, END, ["Average", "Count"])}
    assert s["Count"] > 0 and 0 <= s["Average"] <= 100
```
Fixtures `store` (seeded Store in tmp_path), `sinusoid`, `step1`; `T0 = 2026-12-18T10:00Z`, `T9 = 09:00Z`. Tests freeze "now" by passing `now=` where the function accepts it — `recorded`, `current_value` take optional `now: datetime | None = None`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** `pytest -v` → PASS.
- [ ] **Step 5:** Commit "add SQLite store, seed and stream data service".

### Task 6: Serializers, data servers and points endpoints

**Files:**
- Create: `src/piwebapi_sim/serializers.py`, `src/piwebapi_sim/lookup.py`, `routers/dataservers.py`, `routers/points.py`
- Test: `tests/test_points_api.py`

**Interfaces:**
- Produces:
  - `lookup.py`: `resolve(request, webid: str, *kinds: str) -> Obj` (Full WebId → `store.get(uid)`; Path-Only → `store.get_by_path(path)`; bad WebId → 400 `"Unknown or invalid WebID format: '<webid>'."`; kind mismatch → 400; missing → 404 `"The specified object was not found."`), `resolve_path(request, path: str, kind: str) -> Obj`, `multiple(request, kind: str, paths: list[str], webids: list[str]) -> dict` → `{"Items": [{"Identifier", "IdentifierType": "Path" | "WebID", "Object": <json> | null, "Exception": null | {"Errors": [...]}}]}`, status 200 even if some fail.
  - `webIdType` query param: `Full` (default), `PathOnly`, `IDOnly`, `DefaultIDOnly` (last two treated as `Full`); serializers emit `WebId` and every WebId inside `Links` URLs accordingly via `webid_for(request, obj) -> str`.
  - `serializers.py`: `to_json(request, obj: Obj) -> dict` dispatching by kind; `items(request, objs, self_link) -> dict`; `select_fields(data: dict, selected: str | None) -> dict` (`;`-separated dot paths, `Items.` applies to each item, case-insensitive). Point JSON: `WebId, Id (point_id), Name, Path, Descriptor, PointClass "classic", PointType, DigitalSetName ("" or point name + "_states"), EngineeringUnits, Span 100, Zero 0, Step (true for Digital/String/Int32 step), Future false, DisplayDigits -5, Links{Self, DataServer, Attributes, InterpolatedData, RecordedData, PlotData, SummaryData, Value, EndValue}` (stream links point to `/streams/{webId}/...`). DataServer JSON: `WebId, Id (uuid str), Name, Path, IsConnected true, ServerVersion, ServerTime, Links{Self, Points}`.
  - Routes: `GET /dataservers` (or `?path=` → single object), `GET /dataservers/{webId}`, `GET /dataservers/{webId}/points` (`nameFilter`, `startIndex`, `maxCount`, `selectedFields`), `POST /dataservers/{webId}/points` body `{Name, PointType="Float32", EngineeringUnits="", Descriptor="", PointClass="classic", Generator?}` → 201 + `Location` (default generator `{"type":"sine","amplitude":50,"offset":50,"period":3600}`, `interval_s` 60; duplicate name → 409), `GET /points?path=`, `GET /points/multiple?path=..&path=..` (also `webId=`; `includeMode` ignored), `GET /points/{webId}`, `PATCH /points/{webId}` and `PUT` (same handler; accepts `Name, Descriptor, EngineeringUnits, PointType`) → 204, `DELETE /points/{webId}` → 204. Every GET route accepts `selectedFields` and `webIdType`.

- [ ] **Step 1: Write failing tests:**
```python
def test_list_points_filter(client):
    ds = client.get("/piwebapi/dataservers").json()["Items"][0]
    names = [p["Name"] for p in client.get(ds["Links"]["Points"], params={"nameFilter": "s*"}).json()["Items"]]
    assert names == ["sinusoid", "step1"]

def test_point_by_encoded_path_any_case(client):                       # Review Focus 1
    r = client.get("/piwebapi/points?path=%5C%5Cpisrv01%5CSINUSOID")
    assert r.status_code == 200 and r.json()["Name"] == "sinusoid" and r.json()["WebId"].startswith("F1DP")

def test_create_patch_put_delete_point(client):
    ds = client.get("/piwebapi/dataservers").json()["Items"][0]
    r = client.post(f"/piwebapi/dataservers/{ds['WebId']}/points", json={"Name": "new1", "PointType": "Float32", "EngineeringUnits": "bar"})
    assert r.status_code == 201; loc = r.headers["location"]
    assert client.patch(loc, json={"Descriptor": "d"}).status_code == 204
    assert client.put(loc, json={"EngineeringUnits": "kPa"}).status_code == 204
    assert client.get(loc).json()["EngineeringUnits"] == "kPa"
    assert client.delete(loc).status_code == 204
    r = client.get(loc); assert r.status_code == 404 and r.json()["Errors"]

def test_bad_webid_400(client): assert client.get("/piwebapi/points/garbage").status_code == 400
def test_selected_fields(client):
    j = client.get("/piwebapi/dataservers", params={"selectedFields": "Items.Name"}).json()
    assert j == {"Items": [{"Name": "PISRV01"}]}

def test_points_multiple(client):
    j = client.get("/piwebapi/points/multiple", params=[("path", "\\\\PISRV01\\sinusoid"), ("path", "\\\\PISRV01\\missing")]).json()
    assert j["Items"][0]["Object"]["Name"] == "sinusoid" and j["Items"][0]["Exception"] is None
    assert j["Items"][1]["Object"] is None and j["Items"][1]["Exception"]["Errors"]

def test_path_only_webid_type(client):
    p = client.get("/piwebapi/points", params={"path": "\\\\PISRV01\\sinusoid", "webIdType": "PathOnly"}).json()
    assert p["WebId"].startswith("P1DP") and p["WebId"] in p["Links"]["Value"]
    assert client.get(f"/piwebapi/points/{p['WebId']}").json()["Name"] == "sinusoid"
    assert client.get(f"/piwebapi/streams/{p['WebId']}/value").status_code == 200  # after Task 7

def test_client_built_path_only_webid(client):
    w = make_path_webid("point", "\\\\pisrv01\\Sinusoid")      # client-side, any case
    assert client.get(f"/piwebapi/points/{w}").json()["Name"] == "sinusoid"
```
(The `/streams` assertion in `test_path_only_webid_type` is added in Task 7, not here.)
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** `pytest -v` → PASS.
- [ ] **Step 5:** Commit "add dataserver and point endpoints".

### Task 7: Streams endpoints

**Files:**
- Create: `routers/streams.py`
- Test: `tests/test_streams_api.py`

**Interfaces:**
- Consumes: `data.*`, `resolve`, `parse_time`, `parse_interval`.
- Produces: `stream_target(request, webid) -> tuple[Obj, Obj | None]` returning (point, attribute) — for point WebIds the point; for attribute WebIds with `data_reference == "PI Point"` the referenced point (Task 9 adds the static-attribute branch; here raise 400 for non-point kinds).
- Routes (all under `/piwebapi/streams/{webId}`), defaults from PI: `GET value` (`time` optional → value at time, else current) → TimedValue JSON + `UnitsAbbreviation`; `GET end`; `GET recorded` (`startTime="*-1d"`, `endTime="*"`, `maxCount=1000`) → `{"Links": {}, "Items": [...], "UnitsAbbreviation"}`; `GET interpolated` (`startTime="*-1d"`, `endTime="*"`, `interval="1h"`); `GET plot` (`intervals=24`); `GET summary` (`summaryType` repeatable, default `["Total"]`) → `{"Links": {}, "Items": [{"Type", "Value": TimedValue}]}`; `POST value` (body one TimedValue; `updateOption="Replace"`, `bufferOption` accepted/ignored) → 202; `POST recorded` (body list) → 202, or 207 `{"Items": [{"Status": 400, "Content": {"Errors": [...]}}...]}` on partial errors, 400 when all fail; `DELETE recorded?startTime&endTime` → 204 (removes stored values only). Invalid time/interval → 400.

- [ ] **Step 1: Write failing tests:**
```python
def test_recorded_defaults(client, sin_webid):
    j = client.get(f"/piwebapi/streams/{sin_webid}/recorded").json()
    assert j["UnitsAbbreviation"] == "%" and len(j["Items"]) == 1000   # *-1d @60s = 1441 samples, capped by maxCount

def test_write_without_timestamp_then_read(client, sin_webid):         # Review Focus 4
    assert client.post(f"/piwebapi/streams/{sin_webid}/value", json={"Value": 42.5}).status_code == 202
    assert client.get(f"/piwebapi/streams/{sin_webid}/value").json()["Value"] == 42.5

def test_future_value_visible(client, sin_webid):                       # Review Focus 4
    client.post(f"/piwebapi/streams/{sin_webid}/value", json={"Timestamp": "2030-01-01T00:00:00Z", "Value": 7})
    assert client.get(f"/piwebapi/streams/{sin_webid}/end").json()["Value"] == 7
    items = client.get(f"/piwebapi/streams/{sin_webid}/recorded", params={"startTime": "2029-12-31", "endTime": "2030-01-02"}).json()["Items"]
    assert [i["Value"] for i in items] == [7]

def test_post_recorded_partial_207(client, sin_webid):
    r = client.post(f"/piwebapi/streams/{sin_webid}/recorded", json=[{"Timestamp": "*-1m", "Value": 1}, {"Timestamp": "bad", "Value": 2}])
    assert r.status_code == 207 and r.json()["Items"][1]["Status"] == 400

def test_delete_recorded(client, sin_webid):
    client.post(f"/piwebapi/streams/{sin_webid}/value", json={"Timestamp": "2030-01-01T00:00:00Z", "Value": 7})
    assert client.delete(f"/piwebapi/streams/{sin_webid}/recorded", params={"startTime": "2029-12-31", "endTime": "2030-01-02"}).status_code == 204
    assert client.get(f"/piwebapi/streams/{sin_webid}/recorded", params={"startTime": "2029-12-31", "endTime": "2030-01-02"}).json()["Items"] == []

def test_interpolated_count(client, sin_webid):
    j = client.get(f"/piwebapi/streams/{sin_webid}/interpolated", params={"startTime": "*-2h", "endTime": "*", "interval": "30m"}).json()
    assert len(j["Items"]) == 5

def test_digital_value_shape(client, pump_webid):
    v = client.get(f"/piwebapi/streams/{pump_webid}/value").json()["Value"]
    assert set(v) == {"Name", "Value", "IsSystem"} and v["Name"] in ("Off", "On")

def test_summary(client, sin_webid):
    j = client.get(f"/piwebapi/streams/{sin_webid}/summary", params=[("summaryType","Minimum"),("summaryType","Maximum")]).json()
    assert [i["Type"] for i in j["Items"]] == ["Minimum", "Maximum"]

def test_bad_time_400(client, sin_webid):
    assert client.get(f"/piwebapi/streams/{sin_webid}/recorded", params={"startTime": "nope"}).status_code == 400
```
`POST recorded` items accept PI time expressions for `Timestamp`. Also add the `/streams/{PathOnly WebId}/value` → 200 assertion to `test_path_only_webid_type` from Task 6.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** `pytest -v` → PASS.
- [ ] **Step 5:** Commit "add stream read/write endpoints".

### Task 8: StreamSets endpoints

**Files:**
- Create: `routers/streamsets.py`
- Test: `tests/test_streamsets_api.py`

**Interfaces:**
- Consumes: `stream_target`, `data.*`.
- Routes under `/piwebapi/streamsets`, `webId` query repeated: `GET value` → `{"Links": {}, "Items": [{"WebId", "Name", "Path", "Links": {}, "Value": TimedValue, "UnitsAbbreviation"}]}`; `GET recorded` / `GET interpolated` / `GET end` → same item shape with `"Items": [TimedValue...]` instead of `Value`; `POST value` body `[{"WebId", "Value": TimedValue}]` → 202, or 207 with per-item `{"Status", "Content"}`. Missing `webId` → 400. Unknown WebId in a GET → that item carries `"Errors"` instead of data, overall 200 (one bad tag shouldn't fail a dashboard).

- [ ] **Step 1: Write failing tests:**
```python
def test_streamset_value(client, sin_webid, ramp_webid):
    j = client.get("/piwebapi/streamsets/value", params=[("webId", sin_webid), ("webId", ramp_webid)]).json()
    assert [i["Name"] for i in j["Items"]] == ["sinusoid", "ramp1"]

def test_streamset_one_bad(client, sin_webid):
    j = client.get("/piwebapi/streamsets/value", params=[("webId", sin_webid), ("webId", "F1DPbad")]).json()
    assert "Errors" in j["Items"][1]

def test_streamset_post_partial(client, sin_webid):
    r = client.post("/piwebapi/streamsets/value", json=[{"WebId": sin_webid, "Value": {"Value": 1}}, {"WebId": "nope", "Value": {"Value": 2}}])
    assert r.status_code == 207
```
- [ ] **Steps 2–5:** run FAIL → implement → `pytest -v` PASS → commit "add streamset endpoints".

### Task 9: AF endpoints and attribute values

**Files:**
- Create: `routers/af.py` (asset servers, databases, elements, attributes), `src/piwebapi_sim/configstring.py`
- Modify: `serializers.py` (AF kinds), `routers/streams.py` (`stream_target` static-attribute branch)
- Test: `tests/test_af_api.py`

**Interfaces:**
- Serializers: AssetServer `{WebId, Id, Name, Description, Path, IsConnected true, ServerVersion, Links{Self, Databases}}`; AssetDatabase `{..., Links{Self, Elements, AssetServer}}`; Element `{WebId, Id, Name, Description, Path, TemplateName "", HasChildren, CategoryNames [], Links{Self, Elements, Attributes, Database, Parent}}`; Attribute `{WebId, Id, Name, Description, Path, Type, TypeQualifier "", DefaultUnitsName, DataReferencePlugIn, ConfigString (raw), IsConfigurationItem (true when static), HasChildren (has child attributes), Links{Self, Element, Parent (only for child attributes), Attributes, Value, InterpolatedData, RecordedData, Point (only when the PI Point resolves)}}`.
- `configstring.py` (new file): `resolve_config_string(config: str, attr: Obj, store: Store, settings: Settings) -> tuple[str, dict[str, str]]` → (point path, options). Rules: split on first `;` — the rest is `key=value` pairs separated by `;` (keys case-insensitive, stored as given). Strip a `?<pointid>` suffix (`\\PISRV01\ramp1?12`). Substitute, case-insensitive: `%Server%` → `settings.server_name`, `%Element%` → owning element name, `%..\Element%` → that element's parent element name, `%Attribute%` → attribute name, `%..|Attribute%` → parent attribute name, `%Database%` → database name. A reference without `\\server\` prefix gets `\\{settings.server_name}\` prepended. Unknown `%…%` token → `ValueError`.
- Option effects: `ReadOnly=True` → any write through the attribute (PUT value, stream POSTs) → 400 `"Attribute '<path>' is read-only."`. Other options are stored and ignored.
- A PI Point attribute whose point doesn't resolve: GET of the attribute still works (no `Links.Point`); value/stream reads → 404 `"PI Point not found '<path>'."`.
- `POST /elements/{webId}/attributes` no longer requires the PI Point to resolve at creation (real AF allows dangling references); it still rejects a malformed ConfigString with 400.
- Routes: `GET /assetservers` (+`?path=`), `GET /assetservers/{webId}`, `GET /assetservers/{webId}/assetdatabases`, `GET /assetdatabases/{webId}`, `GET /assetdatabases/{webId}/elements`, `POST /assetdatabases/{webId}/elements` (201), `GET /elements?path=`, `GET /elements/{webId}`, `GET /elements/{webId}/elements`, `POST /elements/{webId}/elements` (201), `PATCH /elements/{webId}` (204), `DELETE /elements/{webId}` (204), `GET /elements/{webId}/attributes` (`nameFilter`; direct children only unless `searchFullHierarchy=true`), `POST /elements/{webId}/attributes` body `{Name, Type="Double", DefaultUnitsName="", DataReferencePlugIn="", ConfigString="", Value?}` (201), `GET /attributes?path=`, `GET /attributes/multiple?path=..&path=..` (also `webId=`; same shape as `/points/multiple`), `GET /elements/multiple?path=..`, `GET /attributes/{webId}`, `GET /attributes/{webId}/attributes` and `POST /attributes/{webId}/attributes` (child attributes, 201), `PATCH /attributes/{webId}` (204), `DELETE /attributes/{webId}` (204), `GET /attributes/{webId}/value` and `PUT /attributes/{webId}/value` (204; PI Point → writes to the point at body Timestamp or now; static → replaces `props.value`).
- `stream_target` for a static attribute returns `(None, attr)`; stream reads then return one TimedValue at `now` with the static value (recorded/interpolated return that single value), writes behave like `PUT /attributes/{webId}/value`.

- [ ] **Step 1: Write failing tests:**
```python
def test_navigate_to_attribute(client):
    srv = client.get("/piwebapi/assetservers").json()["Items"][0]
    db = client.get(srv["Links"]["Databases"]).json()["Items"][0]
    area = client.get(db["Links"]["Elements"]).json()["Items"][0]
    pump = client.get(area["Links"]["Elements"]).json()["Items"][0]
    names = [a["Name"] for a in client.get(pump["Links"]["Attributes"]).json()["Items"]]
    assert names == ["Flow", "Manufacturer", "RatedPower", "Speed", "Status"]

def test_attribute_by_path_and_pi_point_value(client):
    a = client.get("/piwebapi/attributes", params={"path": "\\\\AFSRV01\\Plant\\Area1\\Pump01|Flow"}).json()
    assert a["DataReferencePlugIn"] == "PI Point" and a["WebId"].startswith("F1Ab")
    assert client.put(a["Links"]["Value"], json={"Value": 55.5}).status_code == 204
    p = client.get("/piwebapi/points", params={"path": "\\\\PISRV01\\ramp1"}).json()
    assert client.get(p["Links"]["Value"]).json()["Value"] == 55.5

def test_static_attribute_put_get(client):
    a = client.get("/piwebapi/attributes", params={"path": "\\\\AFSRV01\\Plant\\Area1\\Pump01|Manufacturer"}).json()
    client.put(a["Links"]["Value"], json={"Value": "KSB"})
    assert client.get(a["Links"]["Value"]).json()["Value"] == "KSB"
    assert client.get(f"/piwebapi/streams/{a['WebId']}/value").json()["Value"] == "KSB"

def test_nested_attribute(client):
    flow = client.get("/piwebapi/attributes", params={"path": "\\\\AFSRV01\\Plant\\Area1\\Pump01|Flow"}).json()
    assert flow["HasChildren"] is True
    kids = client.get(flow["Links"]["Attributes"]).json()["Items"]
    assert [k["Path"] for k in kids] == ["\\\\AFSRV01\\Plant\\Area1\\Pump01|Flow|Setpoint"]
    sp = client.get("/piwebapi/attributes", params={"path": "\\\\afsrv01\\plant\\area1\\pump01|flow|setpoint"}).json()
    assert client.get(sp["Links"]["Value"]).json()["Value"] == 50

def test_full_hierarchy_attributes(client):
    pump = client.get("/piwebapi/elements", params={"path": "\\\\AFSRV01\\Plant\\Area1\\Pump01"}).json()
    names = [a["Name"] for a in client.get(pump["Links"]["Attributes"], params={"searchFullHierarchy": "true"}).json()["Items"]]
    assert "Setpoint" in names

def test_config_string_substitution_and_readonly(client):
    sp = client.get("/piwebapi/attributes", params={"path": "\\\\AFSRV01\\Plant\\Area1\\Pump01|Speed"}).json()
    assert sp["ConfigString"] == "\\\\%Server%\\%Element%.Speed;ReadOnly=True"
    assert "Pump01.Speed" in client.get(sp["Links"]["Point"]).json()["Path"]
    assert client.get(sp["Links"]["Value"]).json()["UnitsAbbreviation"] == "rpm"
    r = client.put(sp["Links"]["Value"], json={"Value": 1}); assert r.status_code == 400

def test_dangling_pi_point_reference(client):
    pump = client.get("/piwebapi/elements", params={"path": "\\\\AFSRV01\\Plant\\Area1\\Pump01"}).json()
    r = client.post(pump["Links"]["Attributes"], json={"Name": "Ghost", "DataReferencePlugIn": "PI Point", "ConfigString": "nope_tag"})
    assert r.status_code == 201
    a = client.get(r.headers["location"]).json(); assert "Point" not in a["Links"]
    assert client.get(a["Links"]["Value"]).status_code == 404

def test_attributes_multiple(client):
    j = client.get("/piwebapi/attributes/multiple", params=[("path", "\\\\AFSRV01\\Plant\\Area1\\Pump01|Flow"), ("path", "\\\\AFSRV01\\Plant\\Area1\\Pump01|Flow|Setpoint")]).json()
    assert [i["Object"]["Name"] for i in j["Items"]] == ["Flow", "Setpoint"]

def test_attribute_path_only_webid(client):
    w = make_path_webid("attribute", "\\\\AFSRV01\\Plant\\Area1\\Pump01|Flow")
    assert client.get(f"/piwebapi/streams/{w}/value").status_code == 200
```
Unit tests in `tests/test_configstring.py` for `resolve_config_string`: `"\\\\%Server%\\%Element%.Speed;ReadOnly=True"` on Pump01|Speed → `("\\\\PISRV01\\Pump01.Speed", {"ReadOnly": "True"})`; `"ramp1?12"` → `("\\\\PISRV01\\ramp1", {})`; `"%..\\Element%_%Attribute%"` on Pump01|Flow → `("\\\\PISRV01\\Area1_Flow", {})`; `"%Bogus%"` → `ValueError`.
Also `test_create_and_delete_element`: get `Area1` via `GET /elements?path=\\AFSRV01\Plant\Area1`, `POST {Links.Elements}` `{"Name": "Pump02"}` → 201, `POST` its attributes `{"Name": "Speed", "Type": "Double", "Value": 1450}` → 201, `DELETE` the element → 204, and `GET` the attribute's `Location` → 404. Also `GET /assetdatabases?path=` is supported (add it to the route list).
- [ ] **Steps 2–5:** run FAIL → implement → `pytest -v` PASS → commit "add AF endpoints".

### Task 10: Batch endpoint

**Files:**
- Create: `routers/batch.py`
- Test: `tests/test_batch_api.py`

**Interfaces:**
- `POST /piwebapi/batch` body `{"<id>": {"Method": "GET", "Resource": "<abs or relative url>", "Content": "<json string>"?, "Headers": {}?, "ParentIds": []?, "Parameters": []?, "RequestTemplate": ...(not supported → item 400)}}` → 207 `{"<id>": {"Status", "Headers": {}, "Content": <json or null>}}`.
- Execution: topological order by `ParentIds` (cycle → all involved items 400); a child whose parent's Status ≥ 400 gets Status 409 `{"Errors": ["Parent request failed."]}`. Parameters are JSONPath-lite strings `$.<id>.Content.<Field>(.<Field>|[<n>])*`; value substituted for `{0}`, `{1}`, … in `Resource` and `Content`. Sub-requests run through `httpx.AsyncClient(transport=httpx.ASGITransport(app=request.app), base_url=str(request.base_url))` forwarding the caller's `Authorization` and `X-Requested-With`. Resource absolute URLs are reduced to path+query.

- [ ] **Step 1: Write failing tests:**
```python
def test_batch_chain(client):
    body = {
        "1": {"Method": "GET", "Resource": "http://testserver/piwebapi/points?path=\\\\PISRV01\\sinusoid"},
        "2": {"Method": "GET", "Resource": "/piwebapi/streams/{0}/value", "ParentIds": ["1"], "Parameters": ["$.1.Content.WebId"]},
    }
    j = client.post("/piwebapi/batch", json=body).json()
    assert j["1"]["Status"] == 200 and j["2"]["Status"] == 200 and "Value" in j["2"]["Content"]

def test_batch_parent_failure(client):
    body = {"a": {"Method": "GET", "Resource": "/piwebapi/points/garbage"},
            "b": {"Method": "GET", "Resource": "/piwebapi/streams/{0}/value", "ParentIds": ["a"], "Parameters": ["$.a.Content.WebId"]}}
    j = client.post("/piwebapi/batch", json=body).json()
    assert j["a"]["Status"] == 400 and j["b"]["Status"] == 409

def test_batch_write_needs_write_role(anon_client):
    body = {"w": {"Method": "POST", "Resource": "/piwebapi/simulator/reset"}}
    j = anon_client.post("/piwebapi/batch", json=body, auth=("reader", "reader"))
    assert j.status_code == 403   # outer POST itself needs write role
```
- [ ] **Steps 2–5:** run FAIL → implement → `pytest -v` PASS → commit "add batch endpoint".

### Task 11: Reset, CLI, HTTPS cert, Docker, README, persistence

**Files:**
- Create: `src/piwebapi_sim/__main__.py`, `src/piwebapi_sim/certs.py`, `Dockerfile`, `README.md`
- Modify: `routers/simulator.py` (real reset)
- Test: `tests/test_cli_persistence.py`

**Interfaces:**
- `POST /piwebapi/simulator/reset` → `store.reset()` + `load_seed` → 204.
- `main(argv: list[str] | None = None) -> None`: argparse `--host 0.0.0.0`, `--port 8443`, `--config config.yaml`, `--ssl-cert`, `--ssl-key`, `--gen-cert` (creates `data/cert.pem` + `data/key.pem` via `certs.generate_self_signed(cert_path, key_path, hostnames: list[str]) -> None` — RSA 2048, 825 days, SAN `localhost`, `127.0.0.1`, `socket.gethostname()` — if absent, then serves HTTPS with them); runs `uvicorn.run(create_app(load_settings(config)), ...)`.
- Dockerfile: `python:3.12-slim`, `pip install .`, `EXPOSE 8443`, `CMD ["piwebapi-sim", "--host", "0.0.0.0", "--port", "8443"]`, volume `/app/data`.
- README (Indonesian): run instructions, config reference, auth examples (`curl -u`, Bearer via `/simulator/token`, `curl --negotiate -u :`), Python `requests` and `requests-negotiate-sspi`, n8n HTTP Request node (Basic / Header Auth), .NET `HttpClient` (`UseDefaultCredentials = true`), endpoint table, and a "differences from real PI Web API" section (UTC `t`/`y`, event-weighted summaries, simulated Kerberos/NTLM without ticket validation, `Insert` = upsert, `DELETE /streams/{webId}/recorded` is simulator-only).

- [ ] **Step 1: Write failing tests:**
```python
def test_values_survive_restart(settings):
    c1 = TestClient(create_app(settings), auth=("admin","admin"))
    w = c1.get("/piwebapi/points", params={"path": "\\\\PISRV01\\sinusoid"}).json()["WebId"]
    c1.post(f"/piwebapi/streams/{w}/value", json={"Timestamp": "2030-01-01T00:00:00Z", "Value": 9})
    c2 = TestClient(create_app(settings), auth=("admin","admin"))
    assert c2.get(f"/piwebapi/streams/{w}/end").json()["Value"] == 9

def test_reset_restores_seed(client):
    ds = client.get("/piwebapi/dataservers").json()["Items"][0]
    client.post(f"/piwebapi/dataservers/{ds['WebId']}/points", json={"Name": "tmp1"})
    assert client.post("/piwebapi/simulator/reset").status_code == 204
    assert client.get("/piwebapi/points", params={"path": "\\\\PISRV01\\tmp1"}).status_code == 404

def test_gen_cert(tmp_path):
    generate_self_signed(tmp_path/"c.pem", tmp_path/"k.pem", ["localhost"])
    assert (tmp_path/"c.pem").read_text().startswith("-----BEGIN CERTIFICATE-----")
```
Note: WebIds embed the object UUID stored in SQLite, so a WebId stays valid across restarts — the restart test also proves that.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** `pytest -v` → PASS.
- [ ] **Step 5: Manual smoke** — `python -m piwebapi_sim --port 8443` in background, then:
  - `curl -s -u admin:admin http://localhost:8443/piwebapi/dataservers` → JSON with `PISRV01`
  - `curl -s -i http://localhost:8443/piwebapi` → `401` + 3 `WWW-Authenticate` lines
  - `curl -s --negotiate -u : http://localhost:8443/piwebapi/system/userinfo` → `Name` is the Windows user (NTLM path) or `SIM\simuser`
  - `curl -s -H "Authorization: Bearer sim-static-token" "http://localhost:8443/piwebapi/points?path=%5C%5CPISRV01%5Csinusoid"` → point JSON
  - open `http://localhost:8443/docs` → Swagger lists all routes
  Stop the server by its process id.
- [ ] **Step 6:** Commit "add CLI, HTTPS, Docker and README".
