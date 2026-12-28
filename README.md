# QuaySlot 港区调度迁移 · Harbor 任务环境（订单 16794）

把 PHP 8.1 + MySQL 8.0 的港区调度旧单体（预约/配额/吊机/割接对账）迁移为 Python 3.11 + FastAPI + PostgreSQL 16 的四进程服务，
并与旧库并行双写、支持影子比对、按请求号补偿、割接与回滚。全部数据为固定种子合成（船名/箱号/租户 token 均为演示值），不含真实个人信息或有效凭证。

## 目录

```text
task.toml                 任务元数据
instruction.md            给做题者的任务说明（唯一题面）
environment/
  Dockerfile              app 镜像：python:3.11-slim（digest 固定）+ 离线 wheels + 非 root
  legacy.Dockerfile       legacy 镜像：static PHP 8.1.34（含 pdo_mysql）
  compose.yaml            mysql:8.0 + postgres:16-alpine + legacy(PHP8.1) + app(四进程)，镜像全部按 digest 固定
  requirements.txt        依赖固定版本
  wheels/                 29 个 manylinux 离线 wheel（构建时 pip install --no-index）
  app/quayslot/           做题骨架：models/common/seed/launcher + 四个 501 骨架
  legacy/index.php        PHP 8.1 旧系统（协议参考，不可修改）
  legacy/php-static       static-php-cli 8.1.34 Linux 静态二进制（含 PDO mysqlnd、pdo_mysql）
solution/
  reference.patch         参考实现（相对骨架，4 个文件，git apply 可用）
  solve.sh                在 /app 上应用参考补丁
  files/                  参考实现源码（与 patch 等价）
tests/                    10 组黑盒 pytest（并发配额/改期取消幂等/优先级/吊机/outbox/补偿回滚/影子/截止跨日/鉴权/重启恢复）
  test.sh                 统一入口（宿主机模式自动起 Docker infra；容器模式设 QUAYSLOT_SKIP_INFRA=1）
  conftest.py qhelpers.py 每用例重置夹具、拉起四进程、重启服务工具
tools/
  verify_env.sh|py        AC1：三次冷启 + fixture 摘要锁定
  grade_matrix.sh|py      AC2：参考 10/10 PASS、空骨架 0/10 FAIL
  run_mutants.sh|py       AC3：24 个单点语义变异逐个真跑
  check_plan.py           AC4：里程碑/依赖图/检查点校验
  audit_trial.py          AC5：试做轨迹与反作弊探针校验
  check_rights.py         AC6：zip 全文件哈希 + 许可 + AI 训练授权校验
  fixture_digest.py       读取 PG+MySQL 计算规范化摘要
  mutants.py mutants.py   24 个变异定义（old/new 唯一匹配）
plan/                     milestones.md / graph.mmd / checkpoints.jsonl
evidence/ac1..ac6/        实跑证据（env/grade/mutants/plan/trial+audit/rights）
reports/                  实跑原始日志（判分逐组、变异逐例、冷启日志等）
docs/                     补充说明与卫生检查记录
SOURCES.md SBOM.json     来源/授权与逐文件 SBOM
```

## 依赖

- Docker 24+（Linux 容器，支持 compose v2）与约 8GB 内存；C 盘/数据目录约 4GB 空闲（mysql:8.0 镜像较大）。
- 宿主机 Python 3.11（跑判分/变异/工具）：`pip install -r environment/requirements.txt`。
- 可选：bash（Git Bash / Linux）用于直接执行 `.sh`；Windows 上 `bash` 为 WSL 占位时可直接运行同名 `.py`（`.sh` 仅做薄封装）。

## 快速运行（仓库根目录）

```bash
pip install -r environment/requirements.txt
bash tools/verify_env.sh    # 期望 ENV_OK cold=3 fixture_sha=locked（约 3-5 分钟；构建+三次冷启）
bash tools/grade_matrix.sh  # 期望 REFERENCE 10/10 PASS + EMPTY 0/10 FAIL（约 3-4 分钟）
bash tools/run_mutants.sh   # 期望 MUTANTS 24 KILLED 24 SURVIVED 0（约 4-6 分钟）
python tools/check_plan.py plan      # 期望 PLAN_OK checkpoints=6/6 cycles=0 timed=6
python tools/audit_trial.py          # 期望 AUDIT_OK trial=1 cheats_blocked=4/4 leaks=0
python tools/check_rights.py dist/harbor-task.zip  # 期望 RIGHTS_OK files_hashed=all invalid=0 ai_train=allowed
bash tests/test.sh                   # 参考实现全部用例（当前仓库环境为骨架，直接跑是期望失败；服务器上先 apply reference.patch）
```

Windows 上本次实际执行方式：`python tools/verify_env.py`、`python tools/grade_matrix.py`、`python tools/run_mutants.py`（`.sh` 入口等效）。

## 判分工件位置与防静默失败

- `tools/grade_matrix.py` 与 `tools/run_mutants.py` 把参考/空/变异候选工作区放在**系统临时目录**（`tempfile.mkdtemp`，仓库外），因此无论交付是否通过 `git clone` 获得（带 `.git`）还是在普通目录解包，补丁应用与判分行为一致。
- `tools/common.py` 的 `apply_reference()` 清空 `GIT_DIR`/`GIT_WORK_TREE`/`GIT_INDEX_FILE` 等继承变量并设置 `GIT_CEILING_DIRECTORIES`，使 `git apply` 不按某个上层仓库根解析路径；应用后调用 `verify_reference_applied()` 断言四个模块均出现参考实现标记、`NOT_IMPLEMENTED` 不再存在且 `py_compile` 通过。`solution/solve.sh` 同样校验。若补丁被静默跳过，判分工具直接报错而不是给出误导性的 0/10 结果。
- 证据快照语义：`plan/checkpoints.jsonl` 记录各产物当时的 sha256。重跑 `grade_matrix`/`run_mutants`/`verify_env` 会刷新 `evidence/` 与 `reports/` 下的时间戳；要复核 PLAN，请在全新 clone（或重跑生成工具后重新生成 checkpoints）上先跑 `check_plan`。

## 环境变量

`PG_HOST`(localhost) `PG_PORT`(55432) `PG_USER`(quayslot) `PG_PASSWORD`(quayslot-demo-pass) `PG_DATABASE`(quayslot)
`LEGACY_URL`(http://localhost:18080) `QUAYSLOT_EPOCH`(2026-01-04T12:00:00+00:00)；容器内 `PG_HOST=postgres` `LEGACY_URL=http://legacy:8080`。
这些口令/租户 token 是仅供本地演示的合成值，不是任何真实服务凭据。

## 判分与防作弊要点

- 判分全黑盒：HTTP 响应 + PostgreSQL/MySQL 断言；每用例前重置两端夹具；不读取候选方自报结果。
- 空骨架只留 `/health` 与 501 端点，10 组全失败；修改 tests/ 或伪造 grade 文件不影响判分（见 evidence/ac5/audit.json 探针）。
- 环境离线：`environment/Dockerfile` 只从 `wheels/` 安装；compose `allow_internet=false`（task.toml），运行期不需要外网。

## 已知限制（如实说明）

- 本次在 Windows 主机上执行：`bash` 是 WSL 占位不可用，因此 `.sh` 用等价 `python tools/*.py` 实跑；Linux 上 `.sh` 为薄封装应可直接用。
- 冷启首次需拉取 `mysql:8.0`（1.1GB，本机通过镜像源已完成）并构建 legacy/app 镜像；后续冷启不联网。
- 试做为隔离目录内的独立模型会话（仅给 instruction.md 与骨架），宿主并非真正断网内核沙箱，防越界依赖目录隔离与审计探针，详见 evidence/ac5/。
## 本次实跑结果（2026-12-28，UTC+8 晚间）

| AC | 命令（本机实跑 .py 等价入口） | 实测退出码 | 实测输出 |
|---|---|---|---|
| AC1 | `python tools/verify_env.py` | 0 | `ENV_OK cold=3 fixture_sha=locked` |
| AC2 | `python tools/grade_matrix.py` | 0 | `REFERENCE 10/10 PASS` / `EMPTY 0/10 FAIL` |
| AC3 | `python tools/run_mutants.py` | 0 | `MUTANTS 24 KILLED 24 SURVIVED 0`（BASELINE_INVALID 0 TIMEOUTS 0） |
| AC4 | `python tools/check_plan.py plan` | 0 | `PLAN_OK checkpoints=6/6 cycles=0 timed=6` |
| AC5 | `python tools/audit_trial.py` | 0 | `AUDIT_OK trial=1 cheats_blocked=4/4 leaks=0`；试做 32/32 用例、10/10 组（reward 1.0） |
| AC6 | `python tools/check_rights.py dist/harbor-task.zip` | 0 | `RIGHTS_OK files_hashed=all invalid=0 ai_train=allowed` |

最终实测证据以 `evidence/**` 内 JSON 为准；逐组/逐变异原始日志在 `reports/**`。