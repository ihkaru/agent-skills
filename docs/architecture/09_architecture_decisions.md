# 9. Keputusan Arsitektur (Architecture Decisions - ADR)

> [!INFO] **Architecture Provenance & Freshness**
> - **Verified Commit**: `e1c34a8` (branch: `main`)
> - **Verified Timestamp**: `2026-11-14T03:35:00+07:00`
> - **Tracked Paths**: `skills/`, `config/`, `install.sh`
> - **Drift Status**: `verified`

Dokumen ini mendokumentasikan Rekam Jejak Keputusan Arsitektur (*Architectural Decision Records* - ADR) yang signifikan secara struktural dalam pembentukan sistem `agent-skills`.

---

### ADR-01: Standardisasi Living Architecture & Git Provenance Callout

* **Konteks**: Dokumentasi arsitektur tradisional cepat membusuk (*architecture drift*) karena tidak memiliki penanda waktu atau tautan commit yang dapat diverifikasi oleh pipeline otomatis.
* **Keputusan**: Mewajibkan format modular 12-file arc42 dan menuntut blok `Architecture Provenance & Freshness` di setiap awal berkas markdown. Mengembangkan linter `arc42-lint` untuk memeriksa jarak commit secara otomatis.
* **Konsekuensi Positif**: Dokumentasi selalu terikat dengan versi kode aktual; agen AI dapat langsung mengetahui apakah arsitektur masih valid atau telah basi.
* **Risks Created**: RISK-01

---

### ADR-02: Pustaka Standar Python Murni untuk Kakas Verifikasi Inti

* **Konteks**: Kakas CLI yang mengandalkan pustaka pihak ketiga (`pip install pydantic`, `rich`, `networkx`) sering mengalami kegagalan di mesin pengembang baru atau CI environment karena konflik virtualenv atau ketiadaan koneksi internet saat instalasi.
* **Keputusan**: Menulis seluruh parser AST, boundary checker, detector mock, dan linter menggunakan pustaka bawaan Python (`ast`, `re`, `argparse`, `json`, `subprocess`).
* **Konsekuensi Positif**: Proses bootstrap berlangsung seketika tanpa `pip install`; instalasi berjalan mulus di CachyOS, Ubuntu, Debian, Alpine, maupun macOS.
* **Risks Created**: RISK-02

---

### ADR-03: Kueri Batch OSV.dev Terdistribusi Dibandingkan Database CVE Monolitik

* **Konteks**: Scanner kerentanan tradisional seperti Trivy atau Grype mengharuskan pengunduhan snapshot database CVE ratusan megabyte ke disk lokal sebelum dapat melakukan pemindaian pertama, memicu kelambatan ekstrem pada pre-commit hook dan CI ephemeral runner.
* **Keputusan**: Mengadopsi **Google OSV-Scanner** yang menggunakan Batch Query HTTP/2 ke `api.osv.dev` dengan payload commit hashes/package version.
* **Konsekuensi Positif**: Pemindaian selesai dalam hitungan 1–3 detik; footprint memori sangat kecil; mendukung lebih dari 10 ekosistem bahasa pemrograman secara *agnostic*.
* **Risks Created**: RISK-03

---

### ADR-04: Bypass Staged Files pada Gatekeeper Pra-Commit

* **Konteks**: Memindai seluruh repositori raksasa pada setiap kali developer menjalankan `git commit` menimbulkan latensi yang mengganggu ritme kerja (*friction*).
* **Keputusan**: Menerapkan mode `--staged` pada `osv-scanner-gate` dan `arc42-pre-commit`. Jika tidak ada manifest atau file sumber relevan yang di-*stage*, gatekeeper langsung keluar dengan exit code `0` dalam waktu kurang dari 50 milidetik.
* **Konsekuensi Positif**: Developer experience (DX) tetap sangat responsif; pemindaian mendalam hanya terjadi ketika ada perubahan dependensi atau arsitektur nyata.
* **Risks Created**: RISK-04

---

### ADR-05: `cargo-nextest` Diwajibkan Berpasangan dengan `cargo test --doc`

* **Konteks**: `cargo nextest run` jauh lebih cepat dan lebih informatif daripada `cargo test` (listing test, proses terisolasi per test, retry, timeout, JUnit), tetapi secara eksplisit **tidak mendukung doctest**. Repositori Rust yang menganggap contoh kode di dokumentasi sebagai test akan kehilangan cakupan itu secara senyap ketika berpindah ke nextest, tanpa ada pipeline yang gagal.
* **Keputusan**: Menyediakan gerbang `nextest-gate` yang selalu menjalankan `cargo nextest run` **dan** `cargo test --doc` dalam satu invokasi, dengan format bukti JUnit XML yang stabil, exit code bertipe (`0` lulus/skip, `1` gagal verifikasi, `2` kesalahan lingkungan), serta mode `--staged`, `--json`, dan `--dry-run`. Blok JUnit diinjeksikan via `--tool-config-file` agar konfigurasi nextest repositori tetap utuh.
* **Konsekuensi Positif**: Cakupan doctest tidak bisa hilang tanpa suara; agen memperoleh bukti terstruktur (jumlah lulus/gagal/flaky dan nama test gagal) tanpa mem-parsing log berwarna; retry dan timeout milik profil `ci` repositori tetap dihormati.
* **Risks Created**: RISK-05
