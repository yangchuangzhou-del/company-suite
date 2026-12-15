# CompanySuite 企业级进销存与跨境财务一体化平台

整合 **管伊佳 ERP (`jshERP`)** 与 **AliExpress 全托管商业数据与财务核算系统**，采用**双态同构架构**：
- **本地/局域网桌面一体版（`APP_MODE=desktop`）**：免装环境、商业级防逆向加密打包、H5 手机端自适应、自动热备与数据迁移。
- **≤15 人服务器 Web 版（`APP_MODE=server`）**：Docker Compose 一键部署，自动导入桌面端迁移包，支持 Caddy 自动 HTTPS、Redis 会话与 Binlog 容灾。

---

## 一、工程目录结构

```text
company-suite/
├── erp-boot/                 # Java 8 + Spring Boot ERP 后端（支持内存缓存/Redis 双模、防爆破、BCrypt、ClassFinal 加密）
├── erp-web/                  # Vue 2 + Ant Design Vue ERP 前端（Hash 路由、离线化、H5 弹窗/表格适配）
├── backend/                  # Python FastAPI 统一网关 + AliExpress 财务引擎 + 跨系统联动 & 备份模块
├── frontend/                 # Vue 3 + Element Plus 统一门户（SSO 单点登录、联动中心、H5 抽屉适配、LAN 二维码）
├── server-deploy/            # ≤15 人服务器 Web 版一键部署包（docker-compose.yml / Caddyfile / deploy_server.sh / backup_cron.sh）
├── tools/                    # 作者专用 Ed25519 发卡工具（严禁随安装包分发）
├── keys/                     # 作者私钥目录（严禁随安装包分发）
├── desktop_app.py            # 商业桌面总控启动器（WebView2 + DPAPI + 进程托管 + 逆序安全关停）
└── build_desktop.py          # 一键商业加密打包脚本（Vite + ClassFinal + Cython .pyd + PyArmor + PyInstaller）
```

---

## 二、商业加密桌面一体版打包

### 1. 准备可选便携 MariaDB（如需客户机免装 MySQL/MariaDB）
将 MariaDB 10.11 Win64 便携版解压至 `vendor/mariadb/`（包含 `bin/mysqld.exe`、`bin/mysql.exe`、`bin/mysqladmin.exe`、`bin/mariadb-install-db.exe`），打包脚本会自动将其打入 `dist/CompanySuite企业一体平台/runtime/mariadb`。

### 2. 一键打包命令
```powershell
python build_desktop.py
```
打包产物位于 `dist/CompanySuite企业一体平台/`：
- **Java 层**：`jshERP-encrypted.jar`（ClassFinal 全字节码加密，已内嵌 `erp-web` 且禁用 Swagger）
- **Python 层**：`backend/*.pyd`（9 个核心模块全部经 Cython + MSVC 编译为原生 Win64 `.pyd`，无 `.py/.pyc` 源码暴露），`desktop_app.py` 经 PyArmor 加固
- **前端层**：`sourcemap: false` 混淆构建，无外网追踪脚本
- **运行时防护**：WebView2 禁用 DevTools (`debug=False`)、拦截 `.py/.map/.sql/.yml` 探测、登录 5 次失败锁定 15 分钟、BCrypt 透明升级、API 限流与 `page_size <= 200` 拦截

---

## 三、一分钟升级为 ≤15 人服务器 Web 版

1. 在桌面端 **「联动中心与运维 -> 局域网H5·备份迁移·插件密钥」** 点击 **“立即热备 / 生成服务器迁移包”**，得到 `CompanySuite_Backup_YYYYMMDD_HHMMSS.zip`。
2. 将 `company-suite`（包含已编译的 `erp-boot/target/jshERP-encrypted.jar` 和 `frontend/dist`）与迁移包上传至 Linux 服务器（建议 2核4G+，已装 Docker），在 `server-deploy/` 下执行：
```bash
chmod +x deploy_server.sh backup_cron.sh
./deploy_server.sh --bundle /path/to/CompanySuite_Backup_YYYYMMDD_HHMMSS.zip --domain erp.yourcompany.com
```
3. 脚本自动完成：生成随机高强度 `.env` → 拉起 `mariadb:10.11` 与 `redis:7` → 导入双库 SQL 与图片附件 → 启动 `erp-boot`（Redis 模式）、`ae-gateway`（2 Workers）与 `caddy` 自动 HTTPS。
