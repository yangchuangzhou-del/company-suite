# 企业级进销存与跨境电商财务一体化平台 — 系统级完整架构设计文档

> **文档版本**：v1.0  
> **适用范围**：`company-erp`（管伊佳 jshERP） + `aliExpress`（速卖通全托管财务系统）融合改造  
> **目标形态**：本地/局域网开箱即用桌面一体版（支持 H5） → 可一键无缝升级为 ≤15 人服务器 Web 版

---

## 1. 建设目标与核心架构原则

### 1.1 业务与产品目标
1. **双系统深度打通**：消除 `jshERP`（进销存、仓库、采购、组装、财务总账）与 `aliExpress`（全托管店铺、SKU/BOM 成本、销售订单、JIT/备货发货、月结运费与利润核算）之间的数据孤岛与重复录单。
2. **桌面开箱即用**：客户端无需手动安装 JDK、MySQL、Redis、Python、Node 或 Nginx；双击即用，支持单机与局域网多终端协作。
3. **全端覆盖**：同时支持 PC 桌面原生窗口（WebView2）、局域网其他电脑浏览器、手机 H5 浏览器。
4. **平滑演进能力**：通过“双态同构”设计，未来团队扩展至 **≤15 人在线协同**时，可通过导出迁移包 + 一条命令无缝升级为 Linux 服务器 Web 版，**零业务代码重写**。
5. **企业级安全与高可靠**：保障财务/库存数据不坏库、不丢失、不泄密，防局域网/公网暴力破解，并兼顾商业代码防逆向保护。

### 1.2 核心设计原则：“双态同构”（Same Codebase, Dual-Profile）

| 架构层级 | 本地/局域网桌面一体版 (`APP_MODE=desktop`) | ≤15 人服务器 Web 版 (`APP_MODE=server`) | 同构保障机制 |
| :--- | :--- | :--- | :--- |
| **关系数据库** | 随包便携版 **MariaDB**（`127.0.0.1:13306`） | 容器化 **MySQL 8.0 / MariaDB**（`3306`） | 同为 MySQL 生态，均承载 `jsh_erp` + `aliexpress_erp` 双库，一份 SQL 直接导入迁移 |
| **缓存与锁** | Java 进程内缓存（Caffeine/Map）+ `ReentrantLock`（**免装 Redis**） | 容器化 **Redis 7**（多 Worker 共享会话与锁） | 通过 `CacheService` / `LockService` 接口 + Spring Profile 切换 |
| **入口与路由** | FastAPI 统一网关（`0.0.0.0:8000`）反代 `jshERP`（`127.0.0.1:19999`） | **Caddy / Nginx (HTTPS 443)** + 同款统一网关 | 前端全部采用相对路径 `/api/*`、`/jshERP-boot/*`，零硬编码域名 |
| **鉴权与会话** | 统一登录（复用 `jshERP` 用户表），支持桌面记住登录态 | 强制 `X-Access-Token` 网关级统一鉴权 + 限流锁定 | 统一鉴权中间件与同步插件专属 `X-Extension-Key` |
| **进程托管** | `CompanySuite.exe`（PyWebView2 + 系统托盘 + 进程守护） | `docker-compose.yml` 容器编排 | 业务引擎与外壳解耦，镜像即服务 |

---

## 2. 现有系统盘点与差距分析

| 维度 | `company-erp` (`jshERP`) | `aliExpress`（全托管系统） | 融合必须解决的差异点 |
| :--- | :--- | :--- | :--- |
| **后端技术栈** | Java 8 + Spring Boot 2.0 + MyBatis-Plus | Python 3.10+ + FastAPI + Pandas + Uvicorn | 跨语言整合应采用**网关反代 + 内部 HTTP/DB 协同**，避免互相重写 |
| **前端技术栈** | Vue 2.7 + Ant Design Vue 1.5.2（`history` 模式） | Vue 3.5 + Element Plus + Vite + ECharts | 由统一门户壳通过路由集成，统一修改 `jshERP-web` 为 `hash` 模式并内嵌进 JAR |
| **数据库** | MySQL 8.0（28 个 XML 含大量 MySQL 专有函数） | SQLite（`aliexpress.db`，WAL 模式） | 将 `aliExpress` 数据层同构至 MariaDB/MySQL，并提供首次启动 SQLite 自动迁移工具 |
| **缓存与锁** | 强依赖 Redis（Token/验证码/字典/`RedisLockUtil`） | 无外部缓存 | 为 `jshERP` 增加进程内缓存与本地锁实现，使桌面版摆脱 Redis |
| **用户与权限** | 完整的多租户（`tenant_id`）+ 角色 + 仓库权限 + 按钮权限 | 仅授权校验（`LicenseGuardMiddleware`），无账号体系 | 以 `jshERP` 账号体系为主账号中心，为 `aliExpress` 补齐用户态与店铺权限隔离 |
| **认证安全** | 无盐 MD5 + 4 位图形验证码；**无失败锁定**；区分报错可枚举用户 | **Ed25519 验签** + 硬件指纹 + PyArmor + 反调试 | 补齐账号/IP 双维防爆破锁定、BCrypt 升级、错误统一化及 Java 字节码加固 |
| **外部依赖与插件** | `index.html` 含百度统计与在线翻译；硬编码 `/opt/...` | 拥有 `browser_extension`（默认直连 `127.0.0.1:8000` `/api/upload`） | 清除外网脚本、路径相对化；为 Chrome 插件设计兼容远程地址与专用 Key 鉴权 |

---

## 3. 容易被遗漏的 9 大系统级关键设计（深度补充）

在前期“去 Redis、数据库选型、H5、安全加密”的基础上，实际生产落地还必须提前设计以下 9 个关键工程问题：

### 3.1 Chrome 浏览器同步插件（`browser_extension`）的无缝兼容
- **现状问题**：`aliExpress/browser_extension/background.js` 默认向 `http://127.0.0.1:8000/api/upload` 直传导出文件，且无用户登录态。一旦网关开启统一登录鉴权、或未来升级为远程服务器版，插件请求会被拦截报错。
- **设计方案**：
  1. 在系统“设置 -> 插件同步管理”生成唯一的 **插件同步密钥（`X-Extension-Key`）**（绑定所属租户/店铺权限，可随时重置吊销）；
  2. 升级 `browser_extension` 配置页：支持配置**服务器地址**（桌面默认 `http://127.0.0.1:8000`，升级服务器版后改为 `https://erp.你的域名`）与粘贴同步密钥；
  3. 网关鉴权中间件对 `/api/upload`、`/api/extension/*` 放行合法 `X-Extension-Key`，既不破坏一键同步体验，又杜绝局域网/公网未授权上传风险。

### 3.2 跨境业务单据模型与 ERP 仓储单据的精准语义映射
- **现状问题**：`browser_extension` 同步的模块包含**“JIT 发货记录”**与**“备货入库单（发往速卖通平台官方仓）”**，两者的财务与库存含义完全不同。
- **设计方案**：
  - **JIT 订单发货** → 映射生成 `jshERP` 的 **销售出库单**（扣减公司本地实际库存，关联“速卖通全托管”虚拟客户）。
  - **备货入库单（发往平台仓）** → 在 `jshERP` 中设立独立的虚拟仓库 **“速卖通平台仓（海外/托管仓）”**，备货发货时映射生成 **仓库调拨出库单**（本地主仓 → 平台托管仓），从而让老板能同时看清**“本地仓库存”**与**“平台在途/托管库存”**，避免把已发往平台托管仓的货误认为已销售或已丢失！

### 3.3 跨系统操作的幂等性与异常补偿对账（`sync_task_log`）
- **现状问题**：跨进程调用（`aliExpress` → `jshERP` 生成出库单、或 `jshERP` 采购入库 → 回写 `aliExpress` 成本）时，如果遇到库存不足拦截、网络超时或单边成功，极易导致**重复扣减库存**或**账实不符**。
- **设计方案**：
  - 建立同步任务与幂等表 `sync_task_log`（以 `source_system + biz_type + biz_id` 为唯一索引）。
  - 任何发货单推送生成 ERP 出库单前先检查映射状态，已生成则禁止重复创建（除非对应 ERP 单据已被反审核删除）；失败记录明确标红错误原因（如“SKU 未关联 ERP 商品”或“XX 仓库存不足 3 件”），支持用户补齐库存或绑定映射后**一键重试补偿**。

### 3.4 多币种、汇率快照与时区统一
- **现状问题**：跨境订单涉及 USD / EUR / CNY 结算与平台时间（美西/UTC）和本地北京时间（`+08:00`）差异，而 `jshERP` 默认以人民币（CNY）记账且使用本地时间。
- **设计方案**：
  - 所有跨系统回传到 `jshERP` 的金额**统一折算为本位币 CNY**，并在联动备注与明细中保留原币种与当时结算汇率快照；
  - 统一数据库会话与后端容器时区为 `Asia/Shanghai`，跨境订单原始时间单独以字段留存，避免对账跨日偏差。

### 3.5 ≤15 人团队的“店铺 ↔ 仓库 ↔ 人员”权限边界矩阵
- **现状问题**：开放给 ≤15 人协作时，通常存在“运营 A 只看店铺 1”、“仓管只管 A 仓发货不看采购成本与财务利润”、“财务看全盘”。
- **设计方案**：
  - 在网关/用户拓展表增加 `user_shop_scope`（授权店铺 ID 列表），与 `jshERP` 原生的 `UserDepot`（仓库权限）和角色按钮权限联动：
    - **管理员/财务**：全店铺 + 全仓库 + 全利润成本报表；
    - **店铺运营**：仅可查看所属 `shop_id` 的订单、发货与 SKU 销量，隐藏敏感进货底价（可配置脱敏开关）；
    - **仓库管理员**：仅见自己负责仓库的 `jshERP` 出入库单与备货任务，屏蔽店铺毛利看板。

### 3.6 桌面 WebView2 下的打印与文件下载兼容性
- **现状问题**：PyWebView (Edge WebView2) 环境中，前端常见的 `Blob` URL 下载（如 `ExcelUtils` 导出）或 `vue-print-nb-jeecg` 弹窗打印可能遇到静默失败或无法唤起“另存为”对话框。
- **设计方案**：
  - 后端统一返回标准 `Content-Disposition: attachment; filename*=UTF-8''...` 响应头，触发 WebView2 原生下载器并配置默认保存至用户“下载”目录且自动弹窗提示“打开文件夹”；
  - 重要单据（出库单、条码标签）增加“导出 PDF 并调起系统打印预览”备选通道，兼容热敏打印机与 A4 激光打印机。

### 3.7 局域网多网卡 IP 精准识别、端口冲突漂移与内部防绕过
- **现状问题**：开发/办公电脑常见 Clash 虚拟网卡（`198.18.x.x`）、WSL/Hyper-V/Docker 网卡（`172.16-31.x.x`），`ComputerInfo` 容易抓错 IP 导致手机扫码连不上；此外如果直接暴露 `127.0.0.1:19999`，本机其他进程可能绕过网关。
- **设计方案**：
  1. **智能网卡过滤**：优先按默认路由出口（UDP connect `223.5.5.5:80` 取 `getsockname()`）并剔除虚拟网卡前缀（`198.18.`、`169.254.`、`172.17-31.`），支持托盘下拉手动切换广播网卡 IP；
  2. **端口漂移与内部通信秘钥**：MariaDB (`13306`)、jshERP (`19999`) 若被占用自动顺延探活；网关转发请求到 `jshERP` 时必须携带启动器动态生成的 `X-Internal-Secret` 请求头，`jshERP` 内部联动接口仅校验该秘钥，防止外部或恶意脚本直接请求内部端口。

### 3.8 低配办公电脑内存预算与“一键脱敏诊断包”
- **内存调优预算（确保 8GB 内存办公机流畅运行）**：
  - 便携 MariaDB：`innodb_buffer_pool_size=128M`（整体占 ~180MB）；
  - `jshERP-boot` JVM：`-Xms192m -Xmx512m -XX:+UseG1GC`（整体占 ~400–550MB）；
  - `aliExpress` FastAPI + WebView2：约 ~300–450MB；
  - 整套桌面套件总内存控制在 **1.1GB ~ 1.3GB** 以内。
- **一键诊断包**：托盘增加“导出故障诊断日志”，自动打包近 3 天 `erp.log`、`gateway.log`、`mariadb.err` 与环境端口快照（自动脱敏密码与密钥）。

### 3.9 平滑版本升级与 Schema 自动演进
- **设计方案**：引入统一版本表 `sys_schema_version`（或分别用 Flyway + Python 增量迁移脚本）。无论是桌面端覆盖安装新版 EXE，还是服务器拉取新版 Docker 镜像，启动阶段均自动比对当前版本号并按序执行增量 DDL 脚本，确保老数据零破坏升级。

---

## 4. 总体系统架构设计

### 4.1 架构全景图

```mermaid
flowchart TD
    subgraph Clients["访问终端层"]
        PC["桌面端主窗口 Edge WebView2"]
        LANPC["局域网同事 PC 浏览器"]
        H5["手机 H5 浏览器 (扫码接入)"]
        EXT["Chrome 同步插件 (X-Extension-Key)"]
    end

    subgraph Edge["统一接入与网关层 (桌面:8000 / 服务器:HTTPS 443)"]
        PROXY["Caddy / Nginx (仅服务器模式启用 TLS 与静态加速)"]
        GW["FastAPI 统一门户网关 & 鉴权中间件"]
        SSO["统一登录校验 & 限流防爆破"]
    end

    subgraph Apps["双核心业务引擎层"]
        AE["aliExpress 业务模块 (Python FastAPI + Pandas + BOM)"]
        BRIDGE["跨系统联动协调器 (SKU/成本/库存/出库/总账)"]
        ERP["jshERP-boot (Java 8 + 内嵌 Vue2 静态包)"]
    end

    subgraph Data["双态同构数据与缓存层"]
        CACHE["缓存抽象层 (桌面:内存Cache / 服务器:Redis 7)"]
        DB["MySQL 8.0 / MariaDB 10.11+ (静态加密)"]
        DB_ERP["jsh_erp 库"]
        DB_AE["aliexpress_erp 库"]
        FS["持久化文件目录 (uploads / sku_images / backups)"]
    end

    PC --> GW
    LANPC --> GW
    H5 --> GW
    EXT --> GW
    PROXY --> GW
    GW --> SSO
    GW --> AE
    GW --> ERP
    AE <--> BRIDGE
    BRIDGE <--> ERP
    ERP --> CACHE
    GW --> CACHE
    AE --> DB
    ERP --> DB
    DB --- DB_ERP
    DB --- DB_AE
    AE --> FS
    ERP --> FS
```

### 4.2 统一网关路由规划

| 访问路径前缀 | 目标服务 | 鉴权策略 | 说明 |
| :--- | :--- | :--- | :--- |
| `/` 与 `/portal/*` | 统一门户导航壳（Vue 3） | 公开登录页 / 登录后进入工作台 | 提供统一的左侧/顶部系统切换菜单与 H5 抽屉导航 |
| `/ae/*` 与 `/api/*` | `aliExpress` 前端与 FastAPI | 校验 `X-Access-Token` + `shop_id` 范围 | `/api/health`、`/api/auth/*` 免登录；`/api/upload` 兼容 `X-Extension-Key` |
| `/erp/*` 与 `/jshERP-boot/*` | 反向代理至 `127.0.0.1:19999` | 透传 `X-Access-Token` 由 `jshERP` 鉴权 | `LogCostFilter` 放行静态资源，实现单端口访问 |
| `/bridge/*` | 跨系统联动服务 | `X-Access-Token` + 内部 `X-Internal-Secret` | SKU 映射、成本同步、库存查询、一键出库/请购、财务汇总 |

### 4.3 桌面端启动与安全退出时序图

```mermaid
sequenceDiagram
    participant User as 用户 / 托盘
    participant Launcher as CompanySuite.exe
    participant DB as 便携 MariaDB (13306)
    participant ERP as jshERP.jar (19999)
    participant GW as FastAPI 网关 (8000)

    User->>Launcher: 双击启动
    Launcher->>Launcher: 1. 抢占单实例 Mutex & 检测 WebView2
    Launcher->>Launcher: 2. 加载/生成 DPAPI 密钥 & 校验核心完整性
    Launcher->>DB: 3. 拉起 MariaDB (首次自动初始化 & 导入 SQL/迁移 SQLite)
    DB-->>Launcher: mysqladmin ping 就绪
    Launcher->>ERP: 4. 启动 jshERP (profile=desktop, cache=memory)
    ERP-->>Launcher: /jshERP-boot/platformConfig 就绪
    Launcher->>GW: 5. 启动 FastAPI 网关 (0.0.0.0:8000)
    GW-->>Launcher: /api/health 返回 200
    Launcher->>User: 6. 打开桌面窗口 & 托盘展示局域网二维码

    User->>Launcher: 点击托盘“安全退出” (或系统关机)
    Launcher->>GW: 停止接收新请求并优雅退出
    Launcher->>ERP: 发送优雅停机信号 (等待事务完成)
    Launcher->>DB: 执行 mysqladmin shutdown (InnoDB 刷盘)
    Launcher->>Launcher: 释放 Mutex 退出
```

---

## 5. 数据库与存储架构设计

### 5.1 同构双库规划
- **`jsh_erp` 库**：保留官方 [jsh_erp.sql](file:///d:/works/codes/antigravity/company-erp/jshERP-boot/docs/jsh_erp.sql) 的全部 31 张核心表，新增 `sync_task_log`（或放在 `aliexpress_erp` 中统一管理）。
- **`aliexpress_erp` 库**：将原 `aliexpress.db` 的全部表结构（`shops`、`product_skus`、`order_items`、`monthly_freight_bills`、`other_expenses`、`monthly_sku_settlements`、发货记录、BOM 表等）等价转换为标准 MySQL 8 / MariaDB `InnoDB`（`utf8mb4_general_ci`）表结构，并新增以下核心融合表：

#### 核心融合表结构设计（DDL 规范）

```sql
-- 1. SKU 与 ERP 商品映射表（支持一对一及组合装 BOM 映射）
CREATE TABLE IF NOT EXISTS `sku_erp_mapping` (
  `id` BIGINT NOT NULL AUTO_INCREMENT,
  `shop_id` BIGINT NOT NULL COMMENT '速卖通店铺ID',
  `sku_id` VARCHAR(64) NOT NULL COMMENT '速卖通 SKU ID',
  `sku_code` VARCHAR(100) DEFAULT NULL COMMENT '速卖通商家编码',
  `erp_material_id` BIGINT NOT NULL COMMENT 'jsh_material.id',
  `erp_material_extend_id` BIGINT DEFAULT NULL COMMENT 'jsh_material_extend.id',
  `erp_bar_code` VARCHAR(100) NOT NULL COMMENT 'ERP商品条码',
  `deduct_qty` DECIMAL(16,4) NOT NULL DEFAULT 1.0000 COMMENT '1份销售SKU扣减多少个ERP商品(支持组合装)',
  `default_depot_id` BIGINT DEFAULT NULL COMMENT '默认出库仓库ID',
  `auto_sync_cost` TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否开启成本自动同步',
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_sku_material` (`sku_id`, `erp_material_id`),
  KEY `idx_sku_code` (`sku_code`),
  KEY `idx_erp_bar_code` (`erp_bar_code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='跨境SKU与ERP商品映射表';

-- 2. 跨系统同步与幂等审计表（防重复扣库存 & 失败重试）
CREATE TABLE IF NOT EXISTS `sync_task_log` (
  `id` BIGINT NOT NULL AUTO_INCREMENT,
  `idempotency_key` VARCHAR(128) NOT NULL COMMENT '幂等键 如 AE_SHIP:shop1:ship12345',
  `biz_type` VARCHAR(32) NOT NULL COMMENT 'OUTBOUND_SALE/OUTBOUND_TRANSFER/COST_SYNC/PURCHASE_DRAFT/FINANCE',
  `source_id` VARCHAR(128) NOT NULL COMMENT '源单据ID',
  `target_erp_id` BIGINT DEFAULT NULL COMMENT '生成的ERP单据ID(jsh_depot_head.id等)',
  `target_erp_no` VARCHAR(64) DEFAULT NULL COMMENT '生成的ERP单据编号',
  `status` VARCHAR(16) NOT NULL DEFAULT 'PENDING' COMMENT 'PENDING/SUCCESS/FAILED',
  `error_msg` TEXT COMMENT '失败原因',
  `operator_user_id` BIGINT DEFAULT NULL COMMENT '触发操作人ID',
  `retry_count` INT NOT NULL DEFAULT 0,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_idempotency` (`idempotency_key`),
  KEY `idx_status` (`status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='跨系统业务联动幂等与重试日志';

-- 3. 员工扩展权限与同步插件密钥表
CREATE TABLE IF NOT EXISTS `sys_integration_auth` (
  `id` BIGINT NOT NULL AUTO_INCREMENT,
  `auth_type` VARCHAR(32) NOT NULL COMMENT 'USER_SHOP_SCOPE / EXTENSION_KEY / DEVICE_PIN',
  `subject_id` VARCHAR(64) NOT NULL COMMENT 'userId 或 shopId 或 deviceId',
  `secret_hash` VARCHAR(128) DEFAULT NULL COMMENT '插件Key哈希(不存明文)',
  `scope_json` TEXT COMMENT '授权店铺列表/权限JSON',
  `enabled` TINYINT(1) NOT NULL DEFAULT 1,
  `expires_at` DATETIME DEFAULT NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_subject` (`auth_type`, `subject_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='跨系统店铺权限与插件密钥管理';

-- 4. 数据库版本演进表
CREATE TABLE IF NOT EXISTS `sys_schema_version` (
  `version` VARCHAR(32) NOT NULL,
  `description` VARCHAR(255) NOT NULL,
  `applied_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`version`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
```

### 5.2 存量 SQLite 数据无损迁移策略
当桌面版首次以新架构启动时，自动检测是否存在旧版 [aliexpress.db](file:///D:/works/codes/antigravity/aliExpress/aliexpress.db)（或 `%APPDATA%\AliExpressERP\aliexpress.db`）：
1. 若 `aliexpress_erp.shops` 为空且旧 `aliexpress.db` 存在，自动先备份原 `aliexpress.db` 为 `.bak`；
2. 逐表读取并批量写入 MariaDB `aliexpress_erp`，同步修正自增序列（`AUTO_INCREMENT`）并保留原始 `uploads/`、`sku_images/`；
3. 迁移完成后写入标记文件 `.migrated_to_mariadb`，避免重复迁移。

### 5.3 非结构化文件统一目录规范
所有上传图片、Excel 导入源表、导出缓存与日志均受统一根路径 `DATA_DIR` 管理：
```text
${DATA_DIR}/
├── mysql/                  # 数据库物理文件 (静态加密)
├── uploads/
│   ├── erp/                # jshERP 附件与导出临时文件 (替代原 /opt/jshERP/*)
│   └── ae/                 # 速卖通导入源 Excel 与 SKU 图片 (sku_images)
├── backups/                # 自动热备 AES-256 加密包 (.enc.zip)
└── logs/                   # erp.log, gateway.log, mariadb.err
```

---

## 6. 核心业务打通流程设计

### 6.1 统一登录与 SSO 会话链路
1. 用户在统一入口 `/` 输入 `jshERP` 账号与密码（支持记住设备/验证码防爆破）；
2. 网关转发至 `jshERP-boot` `/user/login` 验证密码并返回 `X-Access-Token` 与角色菜单；
3. 前端把 `X-Access-Token` 存入本地存储；后续访问 `aliExpress` `/api/*` 时，网关自动向内存缓存 / Redis / `jshERP` 内部校验接口核验 Token 有效性与用户绑定的 `shop_id` 权限，**全程一次登录，两边通用**。

### 6.2 业务联动闭环清单

| 联动场景 | 触发方式 | 数据流向与核心处理逻辑 |
| :--- | :--- | :--- |
| **1. SKU 自动建档与绑定** | 自动匹配 + 手工微调 | 定时/一键扫描 `product_skus.sku_code` 与 `jsh_material_extend.bar_code`，自动写入 `sku_erp_mapping`；未匹配 SKU 支持在 UI 中“一键在 ERP 中新建商品”或绑定多个 ERP 原料（组合装）。 |
| **2. 采购成本与 BOM 同步** | 采购入库审核 / BOM 导入 | • **ERP → AE**：`jshERP` 采购入库单审核后，读取最新采购单价/加权库存成本，通过 `/bridge/sync-cost` 自动更新对应 `product_skus.cost_price`。<br>• **AE → ERP**：[bom_mgr.py](file:///D:/works/codes/antigravity/aliExpress/backend/bom_mgr.py) 导入更新 BOM 成本后，可一键写回 ERP 商品采购价。 |
| **3. 实时库存与智能请购** | 看板实时透传 + 一键下单 | 速卖通 SKU 列表实时聚合 `jsh_material_current_stock` 可用库存，结合最近 7/30 天日均销量计算“可售天数”；低于 `safety_stock_days` 标红提示，勾选缺货 SKU 一键向 `jshERP` 推送生成**采购订单（草稿态）**。 |
| **4. JIT/备货出库扣库存** | 发货同步后一键/自动生成 | 按发货单号查 `sync_task_log` 幂等校验 → 按 `sku_erp_mapping`（含组合装系数 `deduct_qty`）汇总待扣物料 → 调用 `jshERP` 内部接口生成**销售出库单**（JIT）或**调拨单**（备货仓入库）→ 回写 `sync_task_log`。 |
| **5. 月结利润与费用入总账** | 月度结账确认时触发 | 将速卖通月度结算放款总额、`monthly_freight_bills`（物流运费）、`other_expenses`（推广/杂费）按预设会计科目，一键推送生成 `jshERP` 的**收款单 / 支出单**（`jsh_account_head`），实现公司财务总账闭环。 |

---

## 7. 全链路安全设计（加密、防爆破、防破解）

### 7.1 登录防暴力破解与局域网传输安全
1. **双维度失败锁定（改造 [UserService.java](file:///d:/works/codes/antigravity/company-erp/jshERP-boot/src/main/java/com/jsh/erp/service/UserService.java#L329-L380) 与网关限流）**：
   - **IP 限流**：网关对 `/user/login` 限制单 IP 每分钟最多 5 次尝试；
   - **账号递增惩罚**：连续输错 3 次强制刷新复杂验证码；连续输错 5 次锁定该账号及来源 IP **15 分钟**，并记录安全审计日志与托盘弹窗提醒；
   - **消除账号枚举**：`USER_NOT_EXIST` 与 `USER_PASSWORD_ERROR` 统一返回 `"账号或密码错误"`。
2. **密码存储升级**：
   - 将 `jshERP` 原有的无盐 MD5 密码校验升级为 **BCrypt（Cost=10）** 兼容模式：老账号首次按 MD5 校验通过后自动重哈希为 BCrypt；新用户直接存储 BCrypt；
   - 检测到账号仍为默认弱密码 `123456` 时，登录后强制弹出“修改初始密码”拦截框。
3. **局域网设备准入与传输加密**：
   - 桌面端开关可随时一键开启/关闭“允许局域网访问”；
   - 手机 H5 扫码 URL 附带一次性局域网配对码（或需在桌面端弹窗点击“允许该设备接入”），并支持一键踢出所有在线局域网终端；
   - **HTTPS 支持**：服务器 Web 版由 Caddy 自动签发 HTTPS（确保手机 H5 可安全调用摄像头扫条码）；桌面版支持开启局域网本地 CA 自签 HTTPS。

### 7.2 本地数据加密与商业防逆向保护

| 防护层 | 桌面一体版实现方案 | 防护目标 |
| :--- | :--- | :--- |
| **数据库静态加密** | 启用 MariaDB `file_key_management` 表空间加密，密钥由 **Windows DPAPI** 绑定本机加密托管 | 防止数据目录文件（`.ibd`）被直接拷走用其他工具读取明文账目 |
| **数据库连接凭证** | 桌面首次启动动态生成 32 位高强度随机 DB 密码，DPAPI 加密存储，运行时通过管道/环境变量注入 | 消除 `application.yml` 中 `root/123456` 硬编码弱口令风险 |
| **Python 引擎加密** | 将网关、授权、`analytics.py`、`etl.py`、`bom_mgr.py` 核心模块通过 **Cython 编译为原生 `.pyd` 二进制**（辅以 PyInstaller 打包） | 彻底解决 PyArmor 试用版文件大小限制导致的 `analytics.py` 暴露问题，包内零核心 `.py/.pyc` |
| **Java 引擎防反编译** | `jshERP.jar` 先经过 **ProGuard** 混淆业务代码，再使用 **ClassFinal / xjar** 对 class 字节码全加密，启动时由内存 Agent 解密加载 | 防止买家或攻击者用 JD-GUI / CFR 直接反编译 `jshERP.jar` 获取源码或删改权限校验 |
| **前端代码保护** | Vite 与 Vue CLI 生产构建强制关闭 `SourceMap`，启用 Terser 压缩混淆并移除调试日志 | 提高前端业务逻辑与接口逆向成本 |
| **授权与完整性防绕过** | 继承强化 [license_mgr.py](file:///D:/works/codes/antigravity/aliExpress/backend/license_mgr.py)：**Ed25519 私钥签名** + 硬件指纹 + HMAC 防时间回拨 + 反调试；增加启动期**核心文件 SHA-256 完整性校验**与 Java/Python 双向验签 | 防止破解者通过单独替换某个校验文件或修改系统时间绕过授权（内部自用版可通过编译参数设为免费白名单模式） |

---

## 8. 容灾与备份架构设计（3-2-1 策略）

### 8.1 本地/局域网桌面一体版容灾
1. **自动一致性热备**：
   - 内置后台备份调度器（每日指定时间 + 每次安全退出前检测距离上次备份超过 24 小时）：调用 `mysqldump --single-transaction --routines --triggers` 对 `jsh_erp` 和 `aliexpress_erp` 做不锁表热备份；
   - 连同 `uploads/` 与 `sku_images/` 打包为 **AES-256 加密压缩包**（文件名含日期与校验码），自动保留最近 30 份滚动清理。
2. **双路径防勒索/防硬盘损坏**：
   - 主备份存于本地 `${DATA_DIR}/backups`；
   - 设置界面提供**“异地同步目录”**选项，用户可指向 NAS 共享盘、移动硬盘或坚果云/OneDrive 同步目录，每次热备自动同步一份副本。
3. **一键恢复**：
   - 在桌面托盘或后台维护页选择历史备份包，系统自动校验 SHA-256、先对当前库做回滚快照、再执行还原重启。

### 8.2 ≤15 人服务器 Web 版容灾
1. **全量 + Binlog 任意时间点恢复（PITR）**：MySQL 容器强制开启 `log-bin`，每天凌晨定时任务全量导出 + 每小时归档增量 Binlog，可恢复到误操作前一分钟。
2. **异地云端冷备**：定时脚本通过 `rclone` / 阿里云 `ossutil` 将加密后的每日备份包推送至云对象存储低频/归档桶（15 人体量每月费用通常仅数元）。

---

## 9. 桌面端交付、局域网共享与 H5 移动端适配

### 9.1 桌面一体版绿色目录结构
```text
CompanySuite/
├── CompanySuite.exe           # 总控桌面外壳 (PyWebView2 + 托盘 + 进程守护 + 局域网二维码)
├── runtime/
│   ├── jre8/                  # jlink/精简版 JRE 8 (~45MB，客户端免装 Java)
│   └── mariadb/               # 便携精简版 MariaDB (~75MB，客户端免装 MySQL)
├── services/
│   ├── erp/jshERP.jar         # 加密一体包 (已内嵌 Vue2 dist，支持 memory/redis 切换)
│   └── gateway/               # Cython + PyInstaller 编译后的 FastAPI 网关与 AliExpress 引擎
├── config/
│   └── app.ini                # 端口、局域网开关、备份策略、异地目录配置
└── data/                      # 统一可迁移数据根目录 (与程序解耦)
```

### 9.2 H5 移动端深度适配改造清单
1. **`jshERP-web`（Ant Design Vue 1.5）移动端修复**：
   - 在 [JeecgListMixin.js](file:///d:/works/codes/antigravity/company-erp/jshERP-web/src/mixins/JeecgListMixin.js#L440-L460) 中针对 `isMobile()` 补充表格横向滚动最小宽度，防止多列表格在手机上挤压变形；查询区域默认折叠，仅保留主搜索框 + “展开筛选”；
   - 改造 [BillModalMixin.js](file:///d:/works/codes/antigravity/company-erp/jshERP-web/src/views/bill/mixins/BillModalMixin.js#L32) 中写死的 `minWidth: 1100` 等大弹窗：当 `isMobile()` 为真时，弹窗自动切换为 **`width: 100vw` 全屏模式**，表单项改为单列竖排；
   - 手机端隐藏多页签栏（`TabLayout`）改用面包屑返回，扩大按钮点击热区，并接入手机 H5 扫码输入商品条码。
2. **`aliExpress`（Vue 3 + Element Plus）移动端修复**：
   - [App.vue](file:///D:/works/codes/antigravity/aliExpress/frontend/src/App.vue) 增加屏幕宽度响应（`< 768px` 时隐藏固定侧边栏，顶部展示汉堡菜单抽屉）；
   - 经营罗盘 ECharts 图表监听容器 `ResizeObserver` 自适应重绘，表格外层增加滑动容器与核心字段优先展示。
3. **离线化清理**：
   - 移除 [jshERP-web/public/index.html](file:///d:/works/codes/antigravity/company-erp/jshERP-web/public/index.html#L263-L319) 中的百度统计与外部在线翻译脚本，字体与静态图标全部本地打包，保证断网纯局域网下秒开。

---

## 10. 一键升级为 ≤15 人服务器 Web 版方案

### 10.1 推荐服务器配置与容器编排
- **硬件要求**：1 台 Linux 服务器（Ubuntu/Debian/CentOS），**2核 4G（推荐 4核 8G）**、40GB+ SSD，安装 Docker & Docker Compose。
- **部署架构（`server-deploy/docker-compose.yml`）**：
  - `caddy`：反代端口 `80/443`，自动申请/续期 Let's Encrypt HTTPS 证书；
  - `mysql`（8.0）：挂载 `/srv/companysuite/mysql`，开启 Binlog；
  - `redis`（7-alpine）：挂载 `/srv/companysuite/redis`，承载会话与锁；
  - `erp-boot`：环境变量 `SPRING_PROFILES_ACTIVE=server`、`ERP_CACHE_TYPE=redis`；
  - `ae-gateway`：环境变量 `APP_MODE=server`、`UVICORN_WORKERS=2`，挂载 `/srv/companysuite/uploads`。

### 10.2 一键迁移升级标准流程（10 分钟上线）
1. **桌面端导出迁移包**：在桌面托盘点击**“导出服务器迁移包”**，自动生成 `migration_bundle_YYYYMMDD.zip`（包含一致性导出的 `jsh_erp.sql`、`aliexpress_erp.sql`、`uploads/` 附件与配置文件）。
2. **服务器一键启动与还原**：将迁移包上传至服务器 `/srv/companysuite/` 目录，执行：
   ```bash
   ./deploy_server.sh --bundle migration_bundle_YYYYMMDD.zip --domain erp.yourcompany.com
   ```
3. **脚本自动完成**：校验迁移包完整性 → 拉起 MySQL 与 Redis 容器 → 自动建库并导入两个 `.sql` → 还原附件目录权限 → 启动 `erp-boot`、`ae-gateway` 与 `caddy` HTTPS → 输出服务器访问地址与管理员核验结果。
4. **插件切换**：团队成员电脑上的 Chrome 同步插件只需将服务器地址从 `http://127.0.0.1:8000` 改为 `https://erp.yourcompany.com` 并填入系统生成的 `X-Extension-Key`，即可无缝继续同步店铺数据。

---

## 11. 分阶段实施路线图与验收标准

| 阶段 | 核心改造内容 | 关键交付物 | 验收标准 |
| :--- | :--- | :--- | :--- |
| **Phase 1：底座同构与合并运行** | • `jshERP-boot` 增加内存缓存/锁实现，内嵌 `jshERP-web` 并清理外网脚本<br>• `aliExpress` 数据库升级支持 MariaDB/MySQL 及 SQLite 自动迁移<br>• FastAPI 统一网关 + 门户切换 + `X-Access-Token` 统一登录 + 插件 `X-Extension-Key` 兼容 | 单端口本地可运行的融合开发版 | 访问 `http://localhost:8000` 一次登录可同时使用速卖通与 ERP 全部功能，无需 Redis，Chrome 插件可正常上传 |
| **Phase 2：桌面一体版与安全加固** | • 集成便携 MariaDB 与精简 JRE 8，升级 `desktop_app.py`（进程守护、优雅关机、多网卡智能识别、二维码托盘）<br>• 登录双维防爆破锁定 + BCrypt 升级 + DB 静态加密/随机密钥<br>• 自动加密热备 + 双路径备份 + 一键恢复 | 可绿色分发的一键运行目录 / 安装包（如需商业加密则附带 Cython + ClassFinal 加固） | 零依赖新电脑双击 EXE 15 秒内打开可用；杀进程/正常退出不坏库；手机扫码可接入局域网 |
| **Phase 3：业务闭环与 H5 适配** | • 落地 `sku_erp_mapping` 与 `sync_task_log`<br>• 打通成本双向同步、实时库存请购、JIT/备货出库扣库、月结入总账<br>• 完成 `jshERP-web` 与 `aliExpress` 全站 H5 响应式适配 | 业务联动模块 + H5 适配版前端 | 速卖通发货可一键生成 ERP 出库单且重试不重复扣库存；手机端可正常查库存、审单、开单 |
| **Phase 4：服务器一键升级包** | • 编写 `server-deploy/` 的 `docker-compose.yml`、Caddy 配置、自动备份/Binlog 脚本与 `deploy_server.sh`<br>• 桌面端增加“导出服务器迁移包”功能 | 服务器一键部署包与升级手册 | 桌面端导出的迁移包可在全新 Linux 服务器一条命令 10 分钟内还原上线并支持 15 人并发 |
