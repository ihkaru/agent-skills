# 6. Alur Eksekusi Sistem (Runtime View)

> [!INFO] **Architecture Provenance & Freshness**
> - **Verified Commit**: `e1c34a8` (branch: `main`)
> - **Verified Timestamp**: `2026-11-14T03:35:00+07:00`
> - **Tracked Paths**: `skills/`, `config/`, `install.sh`
> - **Drift Status**: `verified`

Dokumen ini memetakan alur interaksi dinamis antar komponen selama skenario kritis dalam siklus pengembangan.

---

## 6.1 Skenario 1: Bootstrap Lingkungan Baru (`install.sh`)

Skenario ini terjadi saat developer atau CI/CD runner baru memasang `agent-skills` melalui perintah instalasi satu baris:

```mermaid
sequenceDiagram
    autonumber
    actor Dev as Developer / CI Runner
    participant Inst as install.sh
    participant Sys as System OS / Pacman
    participant Hub as Google GitHub Releases
    participant Target as ~/.gemini/ & ~/.local/bin

    Dev->>Inst: Eksekusi ./install.sh
    Inst->>Target: Buat direktori ~/.gemini/config/skills dan ~/.local/bin
    Inst->>Target: Tautkan konfigurasi skills.json & GEMINI.md
    
    rect rgb(240, 248, 255)
        note over Inst,Hub: Auto-Bootstrap OSV-Scanner
        Inst->>Sys: Cek ketersediaan perintah 'osv-scanner'
        alt Belum Terpasang (Arch/CachyOS & Root)
            Inst->>Sys: pacman -S --noconfirm osv-scanner
        else Distro Lain / Non-Root
            Inst->>Hub: Unduh biner osv-scanner_${OS}_${ARCH} via curl
            Inst->>Target: Simpan & chmod +x ke ~/.local/bin/osv-scanner
        end
    end

    Inst->>Target: Symlink seluruh CLI (osv-scanner-gate, arc42-lint, detect-mocks, nextest-gate, dll.)
    Inst->>Inst: Eksekusi The Gauntlet (8 rangkaian unit tests)
    Inst-->>Dev: Sukses (Semua kakas aktif di PATH terminal)
```

---

## 6.2 Skenario 2: Alur Pra-Commit Gauntlet (`git commit`)

Ketika pengembang atau agen AI menjalankan `git commit` pada repositori proyek:

```mermaid
sequenceDiagram
    autonumber
    actor Agent as AI Agent / Developer
    participant Git as Git Pre-Commit Hook
    participant OSV as osv-scanner-gate (--staged)
    participant Arc as arc42-pre-commit
    participant API as Google OSV.dev API

    Agent->>Git: git commit -m "feat: add payment gateway"
    Git->>OSV: Jalankan pemeriksaan staged files
    
    alt Tidak Ada Manifest/Lockfile yang Di-stage
        OSV-->>Git: Exit 0 (Bypass instan <0.05s)
    else Ada Manifest Di-stage (misal: composer.lock)
        OSV->>API: Batch HTTP Query package hashes
        API-->>OSV: Respon kerentanan CVE
        alt Celah CVE Ditemukan (CVSS >= ambang batas)
            OSV-->>Git: Exit 1 (Tolak commit, tampilkan tabel CVE)
            Git-->>Agent: Commit dibatalkan; rekomendasikan 'osv-scanner fix'
        else Bebas Celah
            OSV-->>Git: Exit 0 (Lulus)
        end
    end

    Git->>Arc: Periksa arsitektur drift & freshness
    alt Dokumentasi Mengalami Drift (>15 commit)
        Arc-->>Git: Exit 1 (Tolak commit)
        Git-->>Agent: Wajib perbarui docs/architecture/
    else Arsitektur Sinkron
        Arc-->>Git: Exit 0 (Lulus)
        Git-->>Agent: Commit berhasil disimpan!
    end
```

---

## 6.3 Skenario 3: Alur Refactoring Berbasis Dampak AST ("Old Coder" Loop)

Ketika agen AI ditugaskan merefaktor atau memperbaiki bug pada fungsi kritis:
1. **Analisis Dampak AST**: Agen mengeksekusi `codegraph-impact <repo> --symbol <TargetSymbol>` untuk memetakan pemanggil (*direct callers*) dan test suite yang terpengaruh.
2. **Penyusunan Tes Hermetis (RED)**: Agen membuat unit test terisolasi yang mendemonstrasikan ekspektasi baru.
3. **Implementasi Bersih (GREEN)**: Agen menulis perubahan implementasi dengan mematuhi batas SRP.
4. **Inspeksi Statis (REFACTOR & GAUNTLET)**:
   - Menjalankan `static-srp-analyzer` untuk memastikan tidak ada fungsi melampaui batas baris.
   - Menjalankan `detect-mocks` untuk memastikan tidak ada mock yang bocor ke kode produksi.
   - Menjalankan `osv-scanner-gate --staged` untuk memastikan tidak ada CVE baru yang masuk.
5. **Bukti Terminal (EVIDENCE)**: Menyajikan log terminal exit code `0` sebagai bukti keberhasilan.

---

## 6.4 Skenario 4: Verifikasi Test Rust Berpasangan (`nextest-gate`)

Skenario ini terjadi ketika agen atau pengembang memverifikasi repositori Rust. `nextest-gate` mengeksekusi dua runner secara berurutan dan tidak pernah menggantikan keduanya dengan satu perintah saja:

```mermaid
sequenceDiagram
    autonumber
    actor Agent as AI Agent / Developer
    participant Gate as nextest-gate (Python)
    participant NX as cargo-nextest
    participant CT as cargo test --doc
    participant FS as target/nextest/<profile>/junit.xml

    Agent->>Gate: nextest-gate --profile ci --json
    Gate->>Gate: Preflight: cek cargo & cargo-nextest di PATH
    alt Toolchain Tidak Lengkap
        Gate-->>Agent: Exit 2 (setup error + petunjuk instalasi)
    else Toolchain Tersedia
        Gate->>Gate: Hapus JUnit basi & tulis tool-config JUnit sementara
        Gate->>NX: cargo nextest run --profile ci --no-fail-fast
        alt Tidak Ada File Rust yang Di-stage (mode --staged)
            Gate-->>Agent: Exit 0 (skip <0.1s, tanpa menyentuh cargo)
        else Test Binary Gagal
            NX-->>Gate: Exit 100 (test gagal) / 101 (build gagal)
            Gate->>FS: Baca JUnit untuk daftar test gagal
        else Test Binary Lulus
            NX-->>Gate: Exit 0
        end
        Gate->>CT: cargo test --doc (doctest yang tidak dijalankan nextest)
        CT-->>Gate: Exit 0 / non-zero + ringkasan "test result:"
        Gate-->>Agent: Exit 0 (lulus) / 1 (verifikasi gagal), payload JSON di stdout
    end
```

Kontrak penting skenario ini:
1. **Doctest tidak pernah opsional di CI.** Flag `--no-doctest` hanya untuk debugging darurat; menghilangkannya berarti contoh kode di dokumentasi berhenti diuji tanpa ada kegagalan pipeline.
2. **Bukti terstruktur.** Laporan JUnit dihapus sebelum eksekusi agar kegagalan build tidak membaca laporan lama, lalu jumlah `passed`/`failed`/`skipped`/`flaky` diteruskan ke agen.
3. **Pemisahan kegagalan.** Kegagalan verifikasi (test, doctest, build, clippy) menghasilkan exit `1`; kegagalan lingkungan (toolchain tidak ada, profil tidak valid) menghasilkan exit `2`.
