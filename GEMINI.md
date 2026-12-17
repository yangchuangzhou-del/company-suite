# CompanySuite 项目工作区规范 (`GEMINI.md`)

> 本项目将 **管伊佳 ERP (`jshERP`)** 与 **AliExpress 全托管财务系统** 融合为**双态同构**平台：支持**本地/局域网商业加密桌面一体版（含 H5）**，并可一键升级为 **≤15 人服务器 Web 版**。  
> 完整系统架构与数据库 DDL 设计见：[docs/SYSTEM_ARCHITECTURE_DESIGN.md](docs/SYSTEM_ARCHITECTURE_DESIGN.md)。

---

## 1. 目录职责边界

- `erp-boot/`：Java 8 + Spring Boot 2.0 ERP 后端（`com.jsh.erp`）。支持 `desktop`（内存缓存 + 本地锁，免 Redis）与 `server`（Redis）双 Profile；内嵌 `erp-web` 静态包；通过 `ClassFinal` 加密输出 `target/jshERP-encrypted.jar`。
- `erp-web/`：Vue 2.7 + Ant Design Vue 1.5.2 ERP 前端（`hash` 路由、无外网统计/翻译依赖、已适配移动端弹窗与表格横向滚动）。构建时需设置 `NODE_OPTIONS=--openssl-legacy-provider`。
- `backend/`：Python 3.10 FastAPI 统一网关 + AliExpress 财务通道 + ERP BOM 出厂价引擎（`erp_bom.py`）+ 防腐层跨系统联动（`erp_bridge.py`）+ 热备/迁移打包（`backup_mgr.py`）。数据库统一适配 **MariaDB 10.11 / MySQL 8**（`jsh_erp` + `aliexpress_erp` 双库）。
- `frontend/`：Vue 3.5 + Element Plus + Vite 统一门户（SSO 单点登录、联动中心 `ErpBridgeView.vue`、同域嵌入 `/jshERP-boot/`、局域网 H5 二维码与移动端抽屉菜单）。
- `desktop_app.py` / `build_desktop.py`：PyWebView2 商业桌面总控启动器与 Cython `.pyd` + PyArmor + ClassFinal + PyInstaller 一键加密打包脚本。
- `server-deploy/`：≤15 人服务器 Web 版 Docker Compose 一键部署包（`caddy` 自动 HTTPS + `mariadb:10.11` + `redis:7` + `erp-boot` + `ae-gateway`）。
- `tools/` & `keys/`：**作者专用发卡签发工具与 Ed25519 私钥目录，严禁打入任何客户发行包或提交版本库**。

---

## 2. 必须遵守的架构与安全红线

1. **双态同构原则**：所有新功能必须同时兼容 `APP_MODE=desktop`（桌面单机/局域网、内存缓存）与 `APP_MODE=server`（Docker + Redis + 多 Worker），不得硬编码外部 Redis 或本机绝对路径（统一基于 `paths.py` 的 `USER_DATA_DIR` 与 `ERP_DATA_DIR`）。
2. **禁止暴露源码、文档与探测路径**：
   - `erp-boot` 默认保持 `erp.swagger.enabled: false`（禁用 `/doc.html`、`/v2/api-docs`）与 `include-stacktrace: never`。
   - `backend/main.py` 默认关闭 `/docs`、`/redoc`、`/openapi.json`（`AE_ENABLE_DOCS=0`）。
   - 前端构建必须保持 `sourcemap: false`，桌面端 `webview.start(debug=False)` 禁止开启开发者工具。
   - 保持 `.py/.pyc/.map/.sql/.yml` 路径拦截、单 IP 速率限制与分页上限（`<= 200`）。
3. **认证与密码规范**：
   - 统一登录复用 `jshERP` 账号与 `X-Access-Token`；`UserService` 已启用“账号+IP” 5 次失败锁定 15 分钟、用户名枚举隐藏及 BCrypt 透明升级（`SchemaEvolutionRunner` 确保 `jsh_user.password` 为 `VARCHAR(120)`）。
   - 前端禁止向 `localStorage` 写入明文密码；浏览器同步插件使用可吊销的 `X-Extension-Key`。
   - 内部桥接 `/jshERP-boot/bridge/*` 必须校验 `X-Internal-Secret`。
4. **DDD 限界上下文与跨系统业务联动规范**：
   - **单一真实源（SSOT）与上下文边界**：`jshERP` + `erp_bom.py` 为物料主数据、仓库库存、BOM 及**出厂价**（`BOM成本 × (1 + 加成比例%)`）的唯一真实源；渠道侧（`aliExpress`）不设 BOM，不污染 `jsh_material` 主表主键。
   - **防腐层映射（ACL）**：平台 SKU 与 ERP 物料统一经 `sku_erp_mapping` 建立 `1:1` 或 `1:N`（组合装扣减比例 `deduct_qty`）翻译关系；出厂价同步自动按组合扣减求和写回渠道 `cost_price`。
   - `aliExpress` **JIT 发货单** 映射 ERP **销售出库单**；**备货入库单** 映射 ERP **仓库调拨单**（调往 `速卖通平台托管仓`）。
   - 所有写入 ERP 的联动操作必须经 `sync_task_log.idempotency_key` 做幂等防重复扣库。
5. **优雅关停与数据安全**：修改 `desktop_app.py` 时必须保留逆序停机流程（先停网关与 Java，再执行 `mysqladmin shutdown`）。
6. **版本迭代、Git 版本号与 DDL 迁移规范（自下一版本迭代生效）**：
   - **DDL 启动期幂等增量迁移**：`aliexpress_erp` / SQLite 库变更收口于 `aliExpress/backend/database.py`（`schema_migrations`），`jsh_erp` 主库变更收口于 `erp-boot/.../SchemaEvolutionRunner.java` 与 `backend/erp_bom.py`；严格遵循只增不删、先判元信息后加列/加索引，禁止手工 SQL 运维。
   - **跟随 Git 版本号构建与暴露**：`build_desktop.py` 与服务构建时自动读取 Git 版本号（`git describe --tags --always --dirty` / 短哈希）写入 `build_profile.json`，并在 `/api/health` 暴露 `app_version` 与 `db_schema_version`。
   - **统一出包与热升级**：统一使用 `build_desktop.py` 出包，保持 `no-store` 禁缓存与前端 `ChunkLoadError` 自动刷新自愈。

---

## 3. 常用环境与关键路径（本机已验证）

- **JDK 8（编译与运行 `erp-boot` 必须使用 JDK 8）**：`%USERPROFILE%\.jdks\jdk8u514-b01`（默认系统 JDK 26 不兼容 Lombok 1.18.12）。
- **ClassFinal 加密 JAR 启动参数注意**：`-javaagent` 参数中的 `-pwd` 后**使用空格**而非等号：`"-javaagent:jshERP-encrypted.jar=-pwd CompanySuite2026!Secret"`。
- **项目专属 Skill**：
  - 打包商业桌面版时优先阅读 `.agents/skills/build-commercial-desktop/SKILL.md`
  - 部署或升级服务器 Web 版时优先阅读 `.agents/skills/server-upgrade-and-deploy/SKILL.md`
