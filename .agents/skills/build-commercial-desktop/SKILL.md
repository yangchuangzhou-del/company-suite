---
name: build-commercial-desktop
description: >-
  Use this skill when building, compiling, encrypting, or packaging the CompanySuite
  desktop all-in-one executable (frontend Vite build, erp-web Webpack build, Maven
  ClassFinal Java encryption, Cython .pyd + PyArmor + PyInstaller packaging, and
  security audit).
---

# Build & Encrypt CompanySuite Desktop Edition

## Prerequisites on Windows
- **JDK 8**: `%USERPROFILE%\.jdks\jdk8u514-b01` (do NOT use JDK 26; Lombok 1.18.12 / Spring Boot 2.0 requires JDK 8).
- **Node**: Requires `NODE_OPTIONS=--openssl-legacy-provider` when building `erp-web/` (Webpack 4 / Vue CLI 3).
- **Python 3.10 + MSVC Build Tools + Cython + PyArmor + PyInstaller**: Required for compiling `backend/*.py` into native Win64 `.pyd` binaries.
- **Optional Portable MariaDB**: Place MariaDB 10.11 Win64 files under `vendor/mariadb/` (`bin/mysqld.exe`, `bin/mysql.exe`, `bin/mysqladmin.exe`, `bin/mariadb-install-db.exe`) before packaging to bundle an embedded DB into `dist/CompanySuite企业一体平台/runtime/mariadb`.

## Full Build Steps
1. Run the unified build script from `company-suite/` root:
   ```powershell
   cd d:\works\codes\antigravity\company-suite
   python build_desktop.py
   ```
   - Pass `--skip-java` if only Python/launcher code changed and `frontend/dist` + `erp-boot/target/jshERP-encrypted.jar` are already up to date.
2. What `build_desktop.py` executes:
   - `frontend/`: `npm run build` (`sourcemap: false`)
   - `erp-web/`: `NODE_OPTIONS=--openssl-legacy-provider npm run build` -> copies `dist/` to `erp-boot/src/main/resources/static/` (deleting any `*.map`).
   - `erp-boot/`: `mvn clean package -DskipTests -Pencrypt` (with `JAVA_HOME` set to JDK 8) -> produces `erp-boot/target/jshERP-encrypted.jar`.
   - `backend/*.py`: Copies sources to `obf_build/csrc/backend/` and compiles all 9 modules into `.pyd` extensions via Cython + MSVC, then obfuscates `desktop_app.py` via PyArmor.
   - `PyInstaller`: Bundles `dist/CompanySuite企业一体平台/CompanySuite企业一体平台.exe`, copies `runtime/jre8` (and `runtime/mariadb` if present in `vendor/mariadb`).
   - Runs `verify_dist_security()` to ensure zero `keys/`, `tools/`, `*.db`, `*.map`, `*.lic`, or uncompiled `backend/*.py` files exist in `dist/`.

## Verification
1. Inspect `dist/CompanySuite企业一体平台/_internal/backend/` to confirm only `*.pyd` binaries exist.
2. If launching `jshERP-encrypted.jar` manually for smoke testing, remember ClassFinal requires a **space** after `-pwd`:
   ```powershell
   & "$env:USERPROFILE\.jdks\jdk8u514-b01\bin\java.exe" "-javaagent:erp-boot\target\jshERP-encrypted.jar=-pwd CompanySuite2026!Secret" -jar erp-boot\target\jshERP-encrypted.jar
   ```
