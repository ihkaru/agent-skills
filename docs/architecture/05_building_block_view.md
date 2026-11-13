# 5. Bagian Penyusun Sistem (Building Block View)

> [!INFO] **Architecture Provenance & Freshness**
> - **Verified Commit**: `e1c34a8` (branch: `main`)
> - **Verified Timestamp**: `2026-11-14T03:35:00+07:00`
> - **Tracked Paths**: `skills/`, `config/`, `install.sh`
> - **Drift Status**: `verified`

Dokumen ini menguraikan dekomposisi hierarki komponen penyusun repositori `agent-skills` (Level-1 dan Level-2 C4 model).

---

## 5.1 Dekomposisi Sistem Level 1 (C4 Container View)

```mermaid
C4Container
    title Dekomposisi Komponen Level 1 - agent-skills Toolchain Hub
    
    Container(craftsman, "Craftsman Coder Core", "Python / AST", "Pemeriksa batas VSA, penganalisis SRP statis, dan CodeGraph blast radius analyzer.")
    Container(arc42, "arc42 Architecture Engine", "Python / CLI", "Linter konsistensi dokumen arc42, pemeriksa drift git provenance, dan pre-commit hook.")
    Container(zeromock, "Zero-Mock Static Detector", "Python / AST", "Pendeteksi kode tiruan palsu, stub kosong, dan fake latency di jalur produksi.")
    Container(osvgate, "OSV-Scanner Security Gate", "Python / Go Binary", "Pemindai kerentanan dependensi lintas bahasa dan antarmuka guided remediation.")
    Container(coolify, "ThinkStation Coolify CLI", "Python / SSH", "Utilitas manajemen kontainer, live log inspection, dan kueri database server remote.")
    Container(rustgate, "Rust Nextest Gate", "Python / Rust Toolchain", "Gerbang verifikasi Rust: cargo-nextest untuk test binary plus cargo test --doc wajib untuk doctest.")
    
    Rel(craftsman, arc42, "Berbagi konvensi verifikasi Gauntlet")
    Rel(osvgate, craftsman, "Menyediakan gerbang keamanan dependensi")
    Rel(zeromock, craftsman, "Memastikan integritas kode produksi")
    Rel(rustgate, craftsman, "Menyediakan bukti eksekusi test Rust (JUnit XML)")
```

---

## 5.2 Tabel Komponen Utama Level 1

Berikut adalah rincian komponen Level 1, keterhubungannya dengan antarmuka formal (`IF-xx`), serta lokasi implementasinya dalam direktori proyek:

| Komponen / Component | Deskripsi Tanggung Jawab | Interface | Lokasi Sumber |
|:---|:---|:---|:---|
| Craftsman Coder Core | Mengorkestrasi aturan SOLID, Single Responsibility Principle (`static-srp-analyzer`), pemetaan dampak AST blast radius (`codegraph-impact`), dan penegakan batas modular arsitektur irisan vertikal (`vsa-boundary-checker`). | IF-01, IF-05 | `skills/craftsman-coder/` |
| arc42 Architecture Engine | Mengelola dokumentasi arsitektur modular 12-bagian, memvalidasi keterlacakan tag mutu Q42, menguji keselarasan interface `IF-xx`, serta memblokir commit yang mengalami *architecture drift* (`arc42-lint`, `arc42-pre-commit`). | IF-01, IF-05 | `skills/arc42-architect/` |
| Zero-Mock Static Detector | Memeriksa AST seluruh file produksi untuk mendeteksi import pustaka mock, *fake sleep*, nilai return bohong (*dummy boolean/zero*), dan polusi berkas catatan agen (`notes.md`). Menegakkan kebijakan Dual-Tier Verification. | IF-01, IF-05 | `skills/zero-mock-detector/` |
| OSV-Scanner Security Gate | Memindai manifest dan lockfile poliglota terhadap database `api.osv.dev` menggunakan Google OSV-Scanner; menyediakan mode pre-commit staged ultra-cepat (`osv-scanner-gate --staged`) dan perbaikan terarah (`osv-scanner fix`). | IF-01, IF-03, IF-05 | `skills/osv-scanner/` |
| ThinkStation Coolify CLI | Menyediakan kakas operasional agnostik untuk menemukan kontainer Docker, memantau *queue deployment*, membaca log langsung, dan mengeksekusi query database dengan kredensial JIT dari Infisical. | IF-01, IF-02, IF-04 | `skills/thinkstation-coolify/` |
| Rust Nextest Gate | Menjalankan `cargo nextest run` (proses terisolasi per test, retry, timeout, JUnit XML) dan **selalu** memasangkannya dengan `cargo test --doc`, karena nextest tidak mengeksekusi doctest. Menyediakan mode `--staged`, `--json`, `--dry-run`, serta exit code bertipe (`0`/`1`/`2`). | IF-01, IF-05 | `skills/rust-nextest-gauntlet/` |

---

## 5.3 Dekomposisi Komponen Level 2 (Detail Internal)

### 1. Craftsman Coder Core (`skills/craftsman-coder/`)
- **`scripts/static_srp_analyzer.py`**: Mengurai AST Python/JS/PHP untuk menghitung metrik panjang class (>180 baris) dan fungsi (>50 baris), serta mendeteksi pemanggilan mentah SQL/HTTP di luar layer adapter.
- **`scripts/codegraph_impact.py`**: Memetakan grafik pemanggilan (*caller-callee graph*) dan menentukan risiko *blast radius* (Low/Medium/High/Critical) sebelum refactoring.
- **`scripts/vsa_boundary_checker.py`**: Memastikan kode di `features/A/` tidak melakukan import langsung ke `features/B/` tanpa melalui mediator/event bus.

### 2. OSV-Scanner Security Gate (`skills/osv-scanner/`)
- **`scripts/osv_scanner_gate.py`**:
  - `is_manifest_file(path)`: Mengidentifikasi berkas manifest/lockfile dari 10+ bahasa pemrograman.
  - `calculate_cvss3_score(vector)`: Menghitung skor CVSS v3.1 desimal murni berbasis formula matematika FIRST.org tanpa pustaka eksternal.
  - `run_osv_scan(...)`: Membungkus eksekusi biner Google OSV-Scanner dengan output JSON terstruktur.
- **`tests/test_osv_scanner_gate.py`**: Rangkaian 9 pengujian hermetis zero-network.

### 3. arc42 Architecture Engine (`skills/arc42-architect/`)
- **`scripts/arc42-lint.py`**: Engine linter arsitektur dengan 8 aturan verifikasi otomatis (`RULE-1` hingga `RULE-8`).
- **`scripts/languages/`**: Kamus bahasa multibahasa (ID, EN, DE, FR, ES, IT, PT) untuk mengenali heading dan pola tabel arsitektur secara internasional.
- **`scripts/arc42-pre-commit`**: Script pembungkus hook Git pre-commit.

### 4. Rust Nextest Gate (`skills/rust-nextest-gauntlet/`)
- **`scripts/nextest_gate.py`**:
  - `run_gate(...)`: Orkestrasi fase berurutan `nextest` → `doctest` → opsional `clippy`, lalu memetakan hasil ke exit code `0`/`1`/`2`.
  - `build_tool_config(profile)`: Menyuntikkan blok `[profile.<profile>.junit]` melalui `--tool-config-file` tanpa menimpa `.config/nextest.toml` repositori dan tanpa kehilangan pengaturan `retries`/`timeout` milik profil repo.
  - `parse_junit(...)`: Membaca `target/nextest/<profile>/junit.xml` menjadi jumlah `passed`/`failed`/`skipped`/`flaky` beserta pesan kegagalan per test.
  - `is_relevant_staged_path(...)`: Filter cepat `--staged` untuk `.rs`, `Cargo.toml`, `Cargo.lock`, `rust-toolchain*`, `clippy.toml`, `.config/nextest.toml`, dan `.cargo/config.toml`.
- **`tests/test_nextest_gate.py`**: 20 pengujian hermetis zero-network, ditambah 1 pengujian integrasi toolchain nyata yang opt-in (`NEXTEST_GATE_INTEGRATION=1`), total 21 test.
- **`references/beautiful-rust-integration.md`**: Catatan integrasi *reference-only* terhadap BeautifulRust pada commit `b971843`.
