---
name: server-upgrade-and-deploy
description: >-
  Use this skill when upgrading from the desktop edition to the <=15-user Linux
  Server Web Edition, exporting migration bundles, configuring Docker Compose /
  Caddy HTTPS, or running server backup/restore operations.
---

# Upgrade & Deploy <=15-User Server Web Edition

## Overview
Desktop and Server editions share the exact same MariaDB schema (`jsh_erp` + `aliexpress_erp`) and codebase, switched via `APP_MODE=server` and `SPRING_PROFILES_ACTIVE=server` (`ERP_CACHE_TYPE=redis`).

## Step 1: Export Migration Bundle from Desktop
1. In the running app, open **「联动中心与运维 -> 局域网H5 · 备份迁移 · 插件密钥」** and click **“立即热备 / 生成服务器迁移包”** (or call `POST /api/system/backups`).
2. Locate the generated `CompanySuite_Backup_YYYYMMDD_HHMMSS.zip` (and its `.sha256` file) in `%APPDATA%\CompanySuite\backups\` (or `<data_dir>/backups/`).
   - It contains `migration_manifest.json`, `sql/jsh_erp.sql`, `sql/aliexpress_erp.sql`, `data/uploads/`, and `data/sku_images/`.

## Step 2: Deploy on Linux Server (Docker + Docker Compose)
1. Ensure `erp-boot/target/jshERP-encrypted.jar` and `frontend/dist` are built.
2. Upload the `company-suite/` repository (excluding `keys/`, `tools/`, `dist/`, `obf_build/`, `*.db`) and the migration ZIP to the Linux server.
3. Run the one-click deployment script inside `server-deploy/`:
   ```bash
   cd server-deploy
   chmod +x deploy_server.sh backup_cron.sh
   ./deploy_server.sh --bundle /path/to/CompanySuite_Backup_YYYYMMDD_HHMMSS.zip --domain erp.yourcompany.com
   ```
   - Omit `--domain` (defaults to `:80`) if deploying on an internal LAN server without a public domain.
4. `deploy_server.sh` automatically:
   - Generates strong random secrets in `.env` (`DB_ROOT_PASSWORD`, `REDIS_PASSWORD`, `INTERNAL_SECRET`).
   - Starts `mariadb:10.11` (with `ROW` Binlog enabled) and `redis:7-alpine`.
   - Restores `jsh_erp.sql`, `aliexpress_erp.sql`, `uploads/`, and `sku_images/`.
   - Starts `erp-boot` (`SPRING_PROFILES_ACTIVE=server`), `ae-gateway` (`APP_MODE=server`, 2 Uvicorn workers), and `caddy` (HTTPS reverse proxy).

## Step 3: Schedule Automated Daily Backups
Configure crontab on the Linux server to run `./backup_cron.sh` daily (retains rolling 30-day archives with SHA-256 checksums in `server-deploy/data/backups/`).
