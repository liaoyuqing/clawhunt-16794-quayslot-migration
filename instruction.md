# QuaySlot 港区集卡预约与堆场吊机协同调度迁移（物流调度·大规模迁移与升级）

## 背景

Alpha/Beta 两个港区目前共用一套 2021 年写成的旧调度单体：`environment/legacy/index.php`（PHP 8.1）+ MySQL 8.0。
它只支持单预约表与人工工班记录，无法承受大促期间的并发抢配额、容器随到随提。
你的任务是把业务迁移到新的四进程服务（Python 3.11 + FastAPI + PostgreSQL 16），与旧系统并行双写，
支持影子比对、按请求号补偿、割接与回滚。旧系统代码与协议已在本仓库 `environment/legacy/index.php` 中给出，**不要修改它**。

## 工作区与运行环境

- 代码在 `/app/quayslot`（本地仓库根下 `environment/app/quayslot`）。
- 已提供的模块：`config.py`（PG_DSN/LEGACY_URL/QUAYSLOT_EPOCH 读取、货类优先级、时钟）、`db.py`（SQLAlchemy engine）、
  `models.py`（完整 PostgreSQL DDL）、`common.py`（鉴权、幂等、outbox、错误处理）、`seed.py`（确定性夹具加载）、
  `launcher.py`（同时拉起四个进程）、以及四个待实现的骨架：`reservation.py`、`quota.py`、`crane.py`、`cutover.py`。
- 只允许修改 `reservation.py`、`quota.py`、`crane.py`、`cutover.py`（可以小幅补充 `common.py` 的纯函数辅助，但不得改变其
  对外语义；不得改 schema/seed/fixtures/旧系统/测试）。判分只看行为。
- 依赖已离线安装（fastapi、uvicorn、sqlalchemy、psycopg、httpx、pytest 等）。**不得访问外网**。
- 启动方式：每个模块支持 `python -m quayslot.<name>`，读取环境变量 `PORT`（默认 8101/8102/8103/8104），监听 127.0.0.1，
  暴露 `/health` → `{"status":"ok","service":"<name>"}`。`app` 由 `create_app(name)` 创建；业务错误统一抛
  `ApiError(status, code, message)`，响应体 `{"error":{"code":"...","message":"..."}}`。
- 时间：业务“当前时间”一律取 `config.now_utc()`（由 `QUAYSLOT_EPOCH` 或 `DEFAULT_EPOCH` 决定），不要用系统时钟。
  种子 epoch 为 2026-01-04T12:00:00Z。
- 环境变量：`PG_HOST/PG_PORT/PG_USER/PG_PASSWORD/PG_DATABASE` 或 `PG_DSN`；`LEGACY_URL`；`QUAYSLOT_EPOCH`；`QUAYSLOT_SEED`。
- 夹具：`quayslot/seed_data.json`，`python -m quayslot.seed --reset` 重建 PostgreSQL 全部表并写入初始数据；
  `POST {LEGACY_URL}/legacy/admin/reset` 重置旧库；`POST {LEGACY_URL}/legacy/admin/fault {"events_fail": N}` 让旧系统接下来 N 次
  `/legacy/events` 返回 503（用于验证 outbox 重试）。判分每个用例前都会重置两端夹具。

## 数据模型（见 models.py）

- `windows`：预约时段（window_id、tenant、service_date、window_start/end（timestamptz）、cutoff_minutes、capacity）。
- `quota`：每个 window 一行（capacity、remaining，约束 remaining ≥ 0）。
- `reservations`：`status` ∈ active/cancelled/bumped；部分唯一索引 `uq_res_active_container(tenant_id, container_no) WHERE status='active'`
  —— 同一个租户同一箱号只能有一个 active 预约；`seq` 用于判定最近写入。
- `idempotency`：request_id 主键，记录 op、fingerprint、status_code、response_json；同一 request_id 只能绑定一种操作+载荷。
- `crane_shifts`：班次（crane_id、service_date、shift_code、capacity_moves、used_moves）。
- `crane_orders`：吊机工单（order_id、crane_id、shift_id、reservation_id、starts_at、ends_at、moves、status、request_id），
  并有 Exclusion 约束 `ex_crane_overlap`：同租户同吊机 active 工单时间区间 `[starts_at, ends_at)` 不得重叠。
- `outbox`：待发事件（event_id 唯一、tenant_id、op、payload jsonb、request_id、status pending/sent、attempts、last_error）。
- `cutover_state`：单行 id=1，phase ∈ dual/cutover/rollback；`cutover_transitions` 记录阶段变更请求。
- `reconcile_runs`：影子/补偿运行记录。

## 租户鉴权

所有 HTTP 端点（除 `/health`）都要求请求头 `X-Tenant-Id` 与 `X-Tenant-Token`，与 `tenants` 表匹配；失败返回 401 `UNAUTHORIZED`。
数据访问一律按该租户隔离：访问其他租户的 reservation/window/shift 一律 404（对应错误码见下）。

## reservation 服务（默认 8101）

通用：先做鉴权；请求体为 JSON；成功后同事务写 `idempotency` 与 `outbox`；阶段为 `rollback` 时所有写操作返回 409 `PHASE_ROLLBACK`。
幂等：同一 request_id 且 op/载荷相同 → 返回已存的 status_code 与响应体，并加 `"replayed": true`；op/载荷不同 → 409 `IDEMPOTENCY_CONFLICT`。

### POST /reservations（成功 201）
body：`{request_id, container_no, cargo_class, window_id, service_date}`。
- 字段缺失 → 400 `MISSING_FIELD`；cargo_class 不是 dry/dangerous/reefer → 400 `INVALID_CARGO_CLASS`；container_no 去空格转大写后为空 → 400 `INVALID_CONTAINER`。
- window 不存在或不属于本租户 → 404 `WINDOW_NOT_FOUND`；`service_date` 与 window.service_date 不等 → 409 `SERVICE_DATE_MISMATCH`；
  当前时间 ≥ window_start − cutoff_minutes → 409 `CUTOFF_PASSED`（边界相等也算过期）。
- 本租户该箱号已有 active 预约 → 409 `ACTIVE_RESERVATION_EXISTS`。
- 名额：用单条原子语句 `UPDATE quota SET remaining = remaining - 1 WHERE window_id=... AND tenant_id=... AND remaining >= 1 RETURNING remaining` 扣减。
  若扣不到（remaining=0）则进入优先级抢占：从该 window 的 active 预约中找**优先级最低**的一单（优先级 dry=1 < dangerous=2 < reefer=3；
  同优先级取 `seq` 最大者），仅当新请求优先级**严格高于**它时，把它置为 `bumped`（写 outbox 事件），新请求占用该名额（remaining 保持 0），
  响应 `bumped` 为该预约 id 列表；否则 409 `QUOTA_EXHAUSTED`。
- 新预约 id：`"res-" + sha256("<tenant>|<container_no>|<request_id>")[:12]`，status=active；container_no 按大写存储。
- 响应：`{reservation_id, request_id, tenant_id, container_no, cargo_class, window_id, service_date, status, remaining, bumped}`。
- 同事务为该预约写一条 outbox：`op="reservation_upsert"`，payload 为该预约完整行（reservation_id、tenant_id、container_no、cargo_class、
  window_id、service_date、status），request_id 为业务请求号；被抢占的旧预约同样写一条 upsert（status=bumped）。
- 并发下必须保证不超卖、同箱号仅一 active：依赖唯一索引并把唯一冲突映射回 409，幂等键冲突则回读重放。

### POST /reservations/{reservation_id}/reschedule（成功 200）
body：`{request_id, window_id, service_date}`。
- 预约不存在或非本租户 → 404 `RESERVATION_NOT_FOUND`；格状态非 active → 409 `RESERVATION_NOT_ACTIVE`。
- 新 window 校验（租户、service_date、cutoff）同上；目标与当前 window 相同 → 409 `SAME_WINDOW`。
- 原子改期：**先**对目标 window 执行带 `remaining >= 1` 的原子扣减，扣不到 → 409 `QUOTA_EXHAUSTED` 且**旧 window 名额不得释放/预约保持不变**；
  扣到后再把旧 window `remaining + 1`，更新预约的 window_id/service_date，写 outbox（reservation_upsert），幂等落库。
- 响应：`{reservation_id, request_id, tenant_id, status, window_id, previous_window_id, service_date, remaining}`（remaining 为目标 window 扣减后的值）。

### POST /reservations/{reservation_id}/cancel（成功 200）
body：`{request_id}`。
- 预约不存在/非本租户 → 404。仅当当前 status 为 active 时：置 cancelled、对应 window `remaining + 1`（**只释放一次**）、写一条 outbox（status=cancelled）。
- cancelled 或 bumped 的预约再次取消：200 且 `released:false`，**不得**改动 quota（bumped 的槽位已由抢占者持有）。
- 响应：`{reservation_id, request_id, tenant_id, status（取消后的状态）, released, remaining}`。

### GET /reservations/{reservation_id} 与 GET /reservations?status=&window_id=
租户内查询。单个不存在 → 404 `RESERVATION_NOT_FOUND`；返回字段同存储行（service_date 为 `YYYY-MM-DD`）。列表返回
`{"reservations": [...]}`，按 (created_at, reservation_id) 升序，支持可选 status、window_id 过滤。

## quota 服务（默认 8102）

- `GET /quotas` → `{"tenant_id":..., "quotas":[{window_id, capacity, remaining, active, service_date}]}`，active 为该 window 当前 active 预约数，按 window_id 排序；只含本租户。
- `GET /quotas/{window_id}` → `{window_id, tenant_id, capacity, remaining, active}`；不存在/跨租户 → 404 `WINDOW_NOT_FOUND`。
- `POST /quotas/{window_id}/capacity` body `{request_id, capacity}`（幂等，成功 200）：capacity 须为 ≥0 的整数（否则 400 `INVALID_CAPACITY`）；
  **行锁**下统计 active 数，若 capacity < active → 409 `CAPACITY_BELOW_ACTIVE`；否则令 `capacity=新值, remaining=新值−active`；
  响应 `{window_id, capacity, remaining, active, request_id}`。
- `POST /quotas/reconcile` body `{request_id, window_id?}`（幂等，成功 200）：对本租户（或指定 window）的 quota 行按 window_id 顺序加行锁，
  以 `remaining = capacity − active` 修复漂移；响应 `{checked, repaired, windows:[{window_id, before, after, active}]（仅发生修复的行）, request_id}`。

## crane 服务（默认 8103）

- `GET /shifts` → `{"shifts":[{shift_id, crane_id, service_date, shift_code, capacity_moves, used_moves}]}`（本租户，按 shift_id 排序）。
- `GET /crane-orders` → `{"orders":[{order_id, crane_id, shift_id, reservation_id, starts_at, ends_at, moves, status}]}`，时间用 UTC ISO（`Z` 结尾）。
- `POST /crane-orders`（成功 201）body `{request_id, reservation_id, crane_id, shift_id, starts_at, ends_at, moves}`：
  - 时间须 ISO-8601 带时区（否则 400 `INVALID_TIMESTAMP`），`ends_at > starts_at`（否则 400 `INVALID_INTERVAL`）；moves 为 ≥1 整数（否则 400 `INVALID_MOVES`）。
  - 预约不存在/非本租户 → 404 `RESERVATION_NOT_FOUND`；非 active → 409 `RESERVATION_NOT_ACTIVE`；shift 不存在/非本租户 → 404 `SHIFT_NOT_FOUND`；
    shift.crane_id ≠ crane_id → 409 `CRANE_SHIFT_MISMATCH`；shift.service_date ≠ 预约 service_date → 409 `SHIFT_DAY_MISMATCH`。
  - 班次容量：单条原子 `UPDATE crane_shifts SET used_moves = used_moves + :moves WHERE shift_id=... AND used_moves + :moves <= capacity_moves RETURNING used_moves`，
    不满足 → 409 `SHIFT_CAPACITY`。
  - 重叠：在同一吊机上，active 工单区间 `[starts_at, ends_at)` 不得重叠（相邻端点不算重叠）；重叠 → 409 `CRANE_OVERLAP`（此前的容量增量必须回滚）。
    不同吊机可同时作业。
  - order_id = `"ord-" + sha256("<tenant>|<request_id>")[:12]`；同事务写 outbox `op="crane_order"`（payload 为该工单行，含 tenant_id 与 ISO 时间）。
  - 响应 `{order_id, request_id, tenant_id, reservation_id, crane_id, shift_id, starts_at, ends_at, moves, status, shift_used_moves}`。
- `POST /crane-orders/{order_id}/cancel` body `{request_id}`（成功 200）：不存在/非本租户 → 404 `ORDER_NOT_FOUND`；仅 active 时置 cancelled、
  对应 shift `used_moves = GREATEST(used_moves − moves, 0)` 一次、写 outbox `crane_cancel`；重复取消 `released:false` 且不改 used_moves。
  响应 `{order_id, request_id, tenant_id, status, released, shift_used_moves}`。
- `POST /crane-orders/{order_id}/reassign` body `{request_id, crane_id, shift_id, starts_at, ends_at}`（成功 200）：
  工单须 active（否则 409 `ORDER_NOT_ACTIVE`）；目标 shift 校验同上，且新 shift.service_date 必须等于旧 shift.service_date（否则 409 `SHIFT_DAY_MISMATCH`）；
  **原子**校验目标班次容量：同班次换时段时容量按 `used_moves + moves − moves` 计算，跨班次按 `target.used_moves + moves ≤ target.capacity_moves`；
  不满足 → 409 `SHIFT_CAPACITY` 且原工单与原班次占用不变；满足后更新旧班次（跨班次时减旧、同班次不减）与工单，再在同一吊机上做排除自身工单的重叠检查
  （重叠 → 409 `CRANE_OVERLAP` 并整体回滚）；响应 `{order_id, request_id, tenant_id, crane_id, shift_id, starts_at, ends_at, moves, status:"active", shift_used_moves}`。

## cutover 服务（默认 8104）

- `GET /cutover/state` → `{phase, pending_outbox, changed_at, changed_by}`。
- `POST /outbox/relay` body `{limit?}`（默认 200，范围 1..1000，否则 400 `INVALID_LIMIT`）：按 id 顺序逐条取 `status='pending'` 的事件，
  POST `{LEGACY_URL}/legacy/events` body `{event_id, request_id, op, payload}`（超时 ≤ 8s）。
  - 旧系统 200/201 → 在同一行上 `status='sent', attempts=attempts+1, sent_at=now, last_error=NULL`；
  - 失败（非 2xx/超时/连接错误）→ `attempts=attempts+1, last_error=...`，保持 pending 并**停止本轮**（保序）；
  - 注意按行处理（不要在 HTTP 调用期间持有长事务），重启后状态必须从数据库恢复。
  - 响应 `{processed, sent, failed, pending}`（pending 为剩余 pending 总数）。
- `POST /cutover/phase` body `{request_id, phase}`（成功 200）：phase ∈ dual/cutover/rollback（否则 400 `INVALID_PHASE`）；
  同一 request_id 重放返回已存结果；不同 phase 复用 request_id → 409 `IDEMPOTENCY_CONFLICT`；当前已是目标 phase → 409 `SAME_PHASE`；
  允许的迁移：dual→{cutover,rollback}，cutover→{rollback,dual}，rollback→{dual,cutover}（否则 409 `INVALID_TRANSITION`）；
  进入 `rollback` 前若仍有 pending outbox → 409 `OUTBOX_PENDING`；否则更新 cutover_state（changed_by=request_id），
  并写一条 `op="phase_set"`、payload `{"phase": phase}`、event_id `phase:<request_id>:<phase>` 的 outbox 事件，
  提交后立即尝试 relay 把 phase_set 推给旧系统；响应 `{request_id, phase, previous_phase, relayed, pending_outbox}`。
  旧系统收到 phase_set 后会拒绝(409 `LEGACY_READONLY`) cutover 阶段的直接写入，rollback/dual 阶段允许直接写入。
- `POST /reconcile/shadow` body `{request_id}`（成功 200，幂等）：读取本租户目标 reservations 全量与旧系统
  `GET {LEGACY_URL}/legacy/reservations?tenant_id=<tenant>`；按 reservation_id 对齐，比较字段
  `container_no, cargo_class, window_id, service_date, status`。差异类型：目标有旧无 → `{reservation_id, kind:"missing_in_legacy"}`；
  旧有目标无 → `{reservation_id, kind:"missing_in_target"}`；字段不同 → `{reservation_id, kind:"field_mismatch", field, target, legacy}`
  （按 reservation_id 排序、字段按上述顺序）。**影子比对不得写任何业务/outbox 数据**，只写 reconcile_runs 与 idempotency。
  响应 `{run_id, mode:"shadow", request_id, tenant_id, checked, mismatch_count, mismatches}`，run_id = `"run-"+sha256("shadow|<tenant>|<request_id>")[:12]`。
- `POST /reconcile/compensate` body `{request_id}`（成功 200，幂等）：做同样的比对；对每个目标有旧无/字段不同的预约，追加一条 outbox upsert
  （事件幂等键 `comp:<request_id>:<reservation_id>`，payload 为目标行）；对旧有目标无的预约追加 `op="reservation_delete"` 事件
  （幂等键 `comp:<request_id>:<reservation_id>:delete`，payload `{reservation_id, tenant_id}`），旧系统删除该行。
  所有事件插入后立即 relay；响应 `{run_id, mode:"compensate", request_id, tenant_id, checked, mismatch_count, mismatches, compensated（本次新插入事件数）, relay:{processed,sent,failed,pending}, pending_after}`，
  并把最终结果写回 idempotency（重放返回相同内容）。run_id = `"run-"+sha256("compensate|<tenant>|<request_id>")[:12]`。
  旧系统事件协议见 `environment/legacy/index.php`（按 event_id 去重；reservation_upsert 应用完整行；reservation_delete 删除；phase_set 更新阶段）。

## 验收测试入口

判分是黑盒的：在干净环境重置夹具后，直接启动四个服务并以 HTTP + 数据库断言验证上列行为，覆盖：并发抢末位配额、改期/取消幂等、
货类优先级与配额修复、吊机班次容量与重叠、双写 outbox 与故障重试、按请求号补偿与割接/回滚、影子比对、截止时点与跨日、租户鉴权、服务重启恢复。
参考实现必须通过全部 10 组；空骨架必须 0 组通过。
