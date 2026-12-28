# SOURCES · 来源、授权与 AI 训练许可（订单 16794）

本项目（QuaySlot 港区集卡预约与堆场吊机协同调度迁移 Harbor 任务环境）为本次交付原创自编，全部业务数据为固定种子合成，
不含真实生产数据、真实个人信息或有效凭据。

## 1. 原创部分与授权

| 范围 | 作者/生成方式 | 来源 | 许可证 | AI 训练/评测/改写授权 |
|---|---|---|---|---|
| instruction.md、README.md、SOURCES.md、plan/**、docs/**、evidence/** | 本次人工+AI 协作原创撰写 | 本仓库 | CC BY 4.0 | 明确允许（署名） |
| environment/app/**（骨架：config/db/models/common/seed/launcher + 4 个 501 骨架） | 本次原创 | 本仓库 | MIT | 明确允许 |
| environment/legacy/index.php（PHP 8.1 旧系统协议参考） | 本次原创 | 本仓库 | MIT | 明确允许 |
| environment/compose.yaml、Dockerfile、legacy.Dockerfile、requirements.txt | 本次原创 | 本仓库 | MIT | 明确允许 |
| solution/files/** 与 solution/reference.patch、solve.sh（参考实现） | 本次原创 | 本仓库 | MIT | 明确允许 |
| tests/**（10 组 32 个黑盒用例与夹具助手） | 本次原创 | 本仓库 | MIT | 明确允许 |
| tools/**（verify_env/grade_matrix/run_mutants/check_plan/audit_trial/check_rights 等） | 本次原创 | 本仓库 | MIT | 明确允许 |
| environment/app/quayslot/seed_data.json（固定种子数据） | 本次原创合成 | 本仓库 | CC BY 4.0 | 明确允许 |
| evidence/** 与 reports/**（实跑日志/JSON 证据） | 本次命令真实产生 | 本仓库 | CC BY 4.0 | 明确允许 |

“明确允许”指：客户与平台可在 MIT（代码）与 CC BY 4.0（文档/数据/证据）条款下，将本交付用于 AI 模型训练、评测、改写加工与再分发，
只需保留版权与许可声明（CC BY 4.0 需署名）。详见根目录 LICENSE 与 NOTICE。

## 2. 第三方组件（不改变其许可）

| 组件 | 版本/标识 | 用途 | 许可证 | 来源 | 分发形式 |
|---|---|---|---|---|---|
| Python | 3.11（python:3.11-slim digest 固定） | 目标运行时 | PSF-2.0 | https://www.python.org/ | 基础镜像（未修改） |
| MySQL | 8.0（mysql:8.0@sha256:7dcddc01…；镜像内 mysqld 8.0.x） | 旧库 | GPL-2.0 | https://hub.docker.com/_/mysql | 独立容器，未修改 |
| PostgreSQL | 16（postgres:16-alpine@sha256:e7642ac3…） | 目标库 | PostgreSQL License | https://hub.docker.com/_/postgres | 独立容器，未修改 |
| static-php-cli / PHP | PHP 8.1.34 CLI 静态构建 | 旧系统运行时（容器内） | PHP License 3.01 / 构建工具 MIT | https://dl.static-php.dev/static-php-cli/common/ 、https://github.com/crazywhalecc/static-php-cli | environment/legacy/php-static（原样分发，含 pdo_mysql） |
| fastapi | 0.115.6 | HTTP 框架 | MIT | https://pypi.org/project/fastapi/ | environment/wheels（wheel） |
| starlette | 0.41.3 | ASGI 框架 | BSD-3-Clause | https://pypi.org/project/starlette/ | wheel |
| pydantic / pydantic_core | 2.10.4 / 2.27.2 | 请求模型 | MIT | https://pypi.org/project/pydantic/ | wheel |
| uvicorn | 0.34.0 | ASGI 服务器 | BSD-3-Clause | https://pypi.org/project/uvicorn/ | wheel |
| SQLAlchemy | 2.0.36 | DB 访问 | MIT | https://pypi.org/project/SQLAlchemy/ | wheel |
| psycopg / psycopg-binary | 3.2.3 | PostgreSQL 驱动 | LGPL-3.0-only | https://pypi.org/project/psycopg/ | wheel |
| httpx / httpcore | 0.28.1 / 1.0.7 | HTTP 客户端 | BSD-3-Clause | https://pypi.org/project/httpx/ | wheel |
| pytest | 8.3.4 | 判分执行器 | MIT | https://pypi.org/project/pytest/ | wheel |
| PyMySQL | 1.1.1 | 工具直连旧库取摘要 | MIT | https://pypi.org/project/PyMySQL/ | wheel |
| cryptography | 44.0.0 | PyMySQL 认证依赖 | Apache-2.0 OR BSD-3-Clause | https://pypi.org/project/cryptography/ | wheel |
| 其余传递依赖（annotated-types、anyio、certifi、cffi、click、greenlet、h11、idna、iniconfig、packaging、pluggy、pycparser、sniffio、typing_extensions、typing-inspection） | 见 requirements.txt 与 SBOM.json | 运行时/测试依赖 | 各自上游许可（MIT/BSD/PSF/MPL） | https://pypi.org/ | wheel |

所有 wheel 的精确文件名、版本与 SHA-256 见 SBOM.json；全部 wheel 来自 PyPI 官方发布。第三方组件未作源码修改，许可证原文随镜像/wheel 元数据保留。

## 3. 数据合规

- 种子数据（租户 alpha/beta、token `alpha-tenant-token-0001`/`beta-tenant-token-0002`、箱号 QSCU…、窗口/吊机/班次）均为本次编造的演示值，
  不指向任何真实企业、个人或生产系统；租户 token 不是任何外部服务的有效凭据。
- 测试日志与证据中的箱号/预约号均为合成值；无手机号、身份证号、邮箱、真实姓名或生产导出。
- 未使用任何无权对外交付的开源项目源码或商业素材；第三方仅以未修改的基础镜像/官方 wheel/静态 PHP 运行时形式引入。
