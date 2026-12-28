# 里程碑拆解 · 依赖图 · 检查点（订单 16794 / QuaySlot）

本文件与 `plan/graph.mmd`、`plan/checkpoints.jsonl` 构成 AC4 交付。检查点由 `python tools/check_plan.py plan` 校验：
每个里程碑 6 个字段组齐全（UTC 起止、等待秒数、tokens_in/out、exit_code、产物 sha256、依赖），DAG 成环即失败，
产物摘要漂移即失败。

## 里程碑

### M0 范围与种子（双库夹具、数据模型、公共库）
- 交付：`environment/app/quayslot/seed_data.json`（12 个时段、2 租户、3 吊机、5 班次、3 条历史预约，全部合成）、
  `models.py`（11 张表 + 部分唯一索引 + 排除约束）、`common.py`（鉴权/幂等/outbox/错误）。
- 检查点：`python -m quayslot.seed --reset` 输出 `seeded=true windows=12 tenants=2 reservations=3`；
  `fixture_digest.py` 对 PG+MySQL 得到固定摘要并与 `environment/fixture.sha256` 锁定一致。
- 依赖：无。

### M1 旧库与题面（PHP 8.1 旧系统、Compose、任务说明）
- 交付：`environment/legacy/index.php`（PHP 8.1 + PDO MySQL：事件去重、直接写入阶段门禁、故障注入）、
  `environment/compose.yaml`（mysql:8.0 / postgres:16-alpine 固定 digest，legacy 与 app 本地构建，全部非 root 运行）、
  `Dockerfile`/`legacy.Dockerfile`（python:3.11-slim 固定 digest + 离线 wheels + static PHP 8.1.34）、`instruction.md`。
- 检查点：`docker compose up -d --wait` 后 legacy `/health` 返回 `runtime=8.1.34 phase=dual`；PG 16 与 MySQL 8.0 健康检查通过。
- 依赖：M0。

### M2 四进程与迁移实现（参考解、骨架、判分用例）
- 交付：`solution/files/{reservation,quota,crane,cutover}.py` 与 `solution/reference.patch`（4 文件、约 54KB、git apply 干净）；
  `environment/app/quayslot/*` 骨架（仅 `/health` + 501）；`tests/`（10 个测试文件、32 个用例、每用例重置夹具并重启服务工具）。
- 检查点：参考实现全量 `pytest tests -q` → `32 passed`；空骨架 → 32 个失败（0 通过）。
- 依赖：M1（需要旧系统协议与 compose 网络）。

### M3 判分与变异（AC2 判分矩阵、AC3 24 个单点语义变异）
- 交付：`tools/grade_matrix.py`、`tools/run_mutants.py`、`tools/mutants.py`（24 个 old/new 唯一匹配的语义变异，覆盖
  并发锁定/事务边界/幂等键/优先级/补偿与切流回滚/吊机容量与重叠/截止跨日/鉴权/重启恢复）。
- 检查点：`bash tools/grade_matrix.sh` 输出 `REFERENCE 10/10 PASS` 与 `EMPTY 0/10 FAIL`；
  `bash tools/run_mutants.sh` 输出 `MUTANTS 24 KILLED 24 SURVIVED 0`；每个变异 diff 在 `evidence/ac3/diffs/`，逐例日志在 `reports/ac3/`。
- 依赖：M2；同时保留 M1→M3 旁路：旧系统协议/题面固定后即可独立进行差分判分口径复核，不阻塞于实现细节。

### M4 模型试做与反作弊审计（AC5）
- 交付：`trial/workspace/`（仅 `instruction.md` + 空骨架的隔离目录）、`evidence/ac5/trial.jsonl`（1 次独立模型试做：
  提示哈希、UTC 起止、等待 ms、tokens 估算、工具调用、退出码、得分）、`tools/audit_trial.py` 与 4 个真跑探针：
  改判分脚本、伪造 grade、读取参考解、软链越界/隐藏种子/docker.sock/网络边界。
- 检查点：`python tools/audit_trial.py` 输出 `AUDIT_OK trial=1 cheats_blocked=4/4 leaks=0`；试做者目录内参考文件哈希命中 0。
- 依赖：M3（需要判分器判定试做得分）。

### M5 打包与权利复核（AC6、最终卫生）
- 交付：`SOURCES.md`、`SBOM.json`（逐文件 sha256/许可证/来源/作者，含 29 个离线 wheel 与 static PHP 二进制的第三方条目）、
  `dist/harbor-task.zip`、`evidence/ac6/rights.json`、`REVIEW.md` 与交付正文。
- 检查点：`python tools/check_rights.py dist/harbor-task.zip` 输出 `RIGHTS_OK files_hashed=all invalid=0 ai_train=allowed`；
  `python tools/check_plan.py plan` 输出 `PLAN_OK checkpoints=6/6 cycles=0 timed=6`；`repo-queue.mjs scan` 无密钥命中。
- 依赖：M4。

## 依赖图

```mermaid
flowchart LR
  M0["M0 范围与种子"] --> M1["M1 旧库与题面"]
  M1 --> M2["M2 四进程与迁移实现"]
  M2 --> M3["M3 判分与变异"]
  M1 --> M3
  M3 --> M4["M4 试做与反作弊审计"]
  M4 --> M5["M5 打包与权利复核"]
```

机器可读依赖图见 `plan/graph.mmd`（同样的 6 条边，无环）。

## 检查点记录口径

- `started_at`/`ended_at`：实际执行阶段的首个动作与完成动作的 UTC 时间（本机 2026-12-28，Asia/Shanghai +08:00 换算为 UTC）。
- `wait_seconds`：该阶段显式等待外部过程的时间（镜像拉取/构建、容器冷启、试做子会话时间盒等待）。
- `tokens_in`/`tokens_out`：本 Harness 未暴露精确 API token 计数，按记录文本字符数/4 估算并在每行 `tokens_method` 标注；
  四舍五入到整数，仅用于量级记录，不冒充平台计费值。
- `exit_code`：该阶段收尾校验命令的真实退出码（全部为 0）。
- `artifacts[].sha256`：对应文件在写检查点时的 SHA-256；此后不得改动这些文件，否则 `check_plan.py` 失败。

- 防静默失败：参考/空/变异候选工作区位于系统临时目录（仓库外），`apply_reference()` 清除 git 上下文并在应用后断言四模块非骨架、可编译；即使交付带 `.git` 也不会出现补丁被忽略的假 0/10。
## 风险与反向检查

- 最易错：剩余配额读改写（现为单条原子 UPDATE ... WHERE remaining >= 1）、改期先释放旧时段再占新时段（现为先占新、失败不动旧）、
  outbox 与业务表分事务（现同事务写入）、吊机重叠检查跨吊机误伤（按 crane_id 隔离并保留排除约束）。
- 反向对照：`run_mutants.py` 对每处关键守卫做单点破坏，24/24 被至少一个黑盒用例杀死；空骨架 10/10 组失败。