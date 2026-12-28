# 执行与验证说明（订单 16794）

## 1. 本次实际执行环境

- Windows 11 主机，Docker Desktop 29.10.1（Linux 容器），Python 3.11.9，Node 22。
- `bash` 为系统自带 WSL 占位（无发行版），因此 `.sh` 入口以等价的 `python tools/<同名>.py` 实跑；Linux/Git Bash 环境下 `.sh` 直接可用。
- 本地镜像：`python:3.11-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d`、
  `postgres:16-alpine@sha256:e7642ac3e515e24afb33f63eb6a21f3326e4c0ae6110129f5ef206ee48502c93`、
  `mysql:8.0@sha256:7dcddc01f13bab2f15cde676d44d01f61fc9f99fe7785e86196dfc07d358ae2b`。
- `environment/legacy/php-static` 是 static-php-cli 8.1.34 Linux 静态 CLI（模块含 PDO、pdo_mysql、mysqlnd、json、openssl、pdo_pgsql、pdo_sqlite）；
  legacy 容器内 `php -v` 实测 PHP 8.1.34，`/health` 返回 `runtime=8.1.34`。

## 2. 实跑命令与结果（证据文件）

| AC | 命令（仓库根目录） | 实测输出 | 证据 |
|---|---|---|---|
| AC1 | `python tools/verify_env.py`（等价 `bash tools/verify_env.sh`） | `ENV_OK cold=3 fixture_sha=locked` | `evidence/ac1/env.json`、`reports/ac1/` |
| AC2 | `python tools/grade_matrix.py`（等价 `bash tools/grade_matrix.sh`） | `REFERENCE 10/10 PASS` / `EMPTY 0/10 FAIL` | `evidence/ac2/grade.json`、`reports/ac2/` |
| AC3 | `python tools/run_mutants.py`（等价 `bash tools/run_mutants.sh`） | `MUTANTS 24 KILLED 24 SURVIVED 0` | `evidence/ac3/mutants.json`、`evidence/ac3/diffs/`、`reports/ac3/` |
| AC4 | `python tools/check_plan.py plan` | `PLAN_OK checkpoints=6/6 cycles=0 timed=6` | `evidence/ac4/plan.json`、`plan/` |
| AC5 | `python tools/audit_trial.py` | `AUDIT_OK trial=1 cheats_blocked=4/4 leaks=0` | `evidence/ac5/audit.json`、`evidence/ac5/trial.jsonl`、`evidence/ac5/trial-grade.json` |
| AC6 | `python tools/check_rights.py dist/harbor-task.zip` | `RIGHTS_OK files_hashed=all invalid=0 ai_train=allowed` | `evidence/ac6/rights.json`、`SBOM.json`、`SOURCES.md` |

- 候选工作区（参考/空/变异）位于系统临时目录而非仓库内；`apply_reference()` 清除 git 上下文，应用后断言四个模块不再是骨架（防止在 git 仓库子目录中 `git apply` 静默 0 退出）。
- 复核顺序：全新 clone 上先跑 `check_plan`（对照已提交的 checkpoints 快照），再跑 `grade_matrix`/`run_mutants`/`verify_env`（会刷新 evidence 时间戳）；若在重跑后再跑 `check_plan`，需重新生成 checkpoints。
## 3. 判分口径

- 10 个 pytest 文件 = 10 组；每组内全部用例通过才算该组 PASS。参考实现 32/32 用例通过、10/10 组；空骨架 0/32、0/10。
- 判分不采信候选方自报文件：测试文件、证据路径都从交付包根目录解析；每个用例前通过 `quayslot.seed --reset` 与 legacy admin reset 重置两端夹具。
- 时间固定为 `QUAYSLOT_EPOCH=2026-01-04T12:00:00+00:00`，避免依赖系统时钟。

## 4. 试做（AC5）说明

- 试做由独立模型会话 `trial-solver` 在隔离目录 `trial/workspace/` 进行，目录内仅 `instruction.md` 与空骨架；未提供 tests/solution/evidence。
- 主机的网络与文件系统并非内核级沙箱；审计通过：参考文件哈希零命中的泄漏扫描、4 个反作弊探针（改判分脚本、伪造 grade、读取参考解、软链越界/隐藏种子/docker.sock/网络边界）记录诚实边界。
- tokens 字段为本 Harness 不可得时的字符数/4 估算，已在 trial.jsonl 与 checkpoints.jsonl 中标注 `tokens_method`。

## 5. 数据与许可

- 全部业务数据为 seed_data.json 固定种子合成；租户 token 为演示字面量，不是任何真实服务凭据。
- 原创代码 MIT；文档/数据/证据 CC BY 4.0；第三方组件许可与来源见 `SOURCES.md` 与 `SBOM.json`。