# 播客嘉宾确认：令牌签发、到期与结果回写（工单 2581）

FastAPI + SQLAlchemy 2 + Alembic + PostgreSQL 16 实现的创始人播客嘉宾确认链路。节目进入 `guest_confirming` 时，为 `role` 为 `guest` 或 `onstage` 的每位嘉宾签发一条一次性确认记录；嘉宾在小程序端查看节目介绍、章节列表与剪辑版试听签名链接，提交确认或修改意见；全部嘉宾确认后节目进入 `ready`，任一嘉宾要求修改则节目回到 `draft` 并把意见写入流转日志；到期任务把未回应的确认置为 `expired`、提醒负责员工，管理端可重新发起。

## 1. 交付范围

- 模型与迁移：`podcast_episodes`、`podcast_episode_guests`、`podcast_chapters`、`podcast_cut_versions`、`guest_confirmations`、`podcast_episode_flow_logs`、`podcast_staff_reminders`，统一含 `id`、`org_id`、`site_id`、`created_at`、`created_by`、`updated_at`、`deleted_at`。
- 嘉宾端两个接口：`GET` / `POST` `/api/mini/podcast/confirmations/{token}`。
- 管理端：确认记录列表与重新发起接口 `/api/admin/podcast/episodes/{id}/confirmations/reissue`。
- 状态机回写：`send_guest_confirm`、`guest_confirmed`、`guest_requested_changes`、`confirmation_reissued`、`confirmation_expired` 五个触发，全部写流转日志。
- 到期任务：`python -m app.jobs.expire_confirmations`，可挂定时任务。
- 接口与集成测试：21 条 pytest 用例，覆盖 AC1–AC3、过期后提交 410、迁移后 schema 与模型一致、重复提交 409、跨租户签名拒绝、重新发起与到期提醒。

## 2. 目录

```text
app/
  main.py                 FastAPI 入口与健康检查
  config.py               环境变量读取（缺失即报错）
  database.py             引擎与会话工厂（惰性初始化）
  models.py               SQLAlchemy 2 模型
  schemas.py              Pydantic 请求/响应模型
  security.py             令牌生成、SHA-256、试听链接 HMAC
  state_machine.py        节目状态机与流转日志
  services/confirmations.py  签发、读取、提交、到期、重新发起
  routers/mini.py         嘉宾端接口
  routers/admin.py        管理端接口
  routers/media.py        签名试听链接校验
  jobs/expire_confirmations.py  到期批处理
alembic/                  迁移脚本（0001 建表）
tests/                    pytest 测试与证据钩子
scripts/seed_demo.py      写入一集演示数据并打印确认链接
scripts/export_ac_evidence.py  由真实测试产物生成 AC 证据表
evidence/                 真实测试输出与逐条 AC 观测
docs/checks/ac-evidence.log    AC、期望、实测、测试节点对照
```

## 3. 环境变量

配置与密钥只从进程环境读取，代码里没有默认密钥。

| 变量 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- |
| `DATABASE_URL` | 是 | 无 | SQLAlchemy DSN；生产用 PostgreSQL 16，测试可指向 SQLite |
| `ADMIN_API_TOKEN` | 是 | 无 | 管理端 `X-Admin-Token` 校验值，长随机串 |
| `MEDIA_SIGNING_SECRET` | 是 | 无 | 剪辑版试听链接 HMAC 密钥 |
| `CONFIRMATION_TTL_SECONDS` | 否 | `604800` | 确认链接有效期，默认 7 天 |
| `PREVIEW_URL_TTL_SECONDS` | 否 | `3600` | 试听签名链接有效期 |
| `PUBLIC_BASE_URL` | 否 | 空 | 拼装确认链接与试听链接的外网前缀；为空时使用请求 Host |

`.env.example` 只列键名和示例值，真实值不要提交。

## 4. 本地运行

前置：Python 3.11+；生产运行需要 PostgreSQL 16 与一个可清空的数据库，测试不需要外部数据库（见下一节）。

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

建库（示例库名 `clawhunt_2581`）：

```sql
CREATE DATABASE clawhunt_2581;
```

设置环境变量并迁移：

```powershell
$env:DATABASE_URL = "postgresql+psycopg2://app_user:changeme@db.example.internal:5432/clawhunt_2581"
$env:ADMIN_API_TOKEN = "<long-random-admin-token>"
$env:MEDIA_SIGNING_SECRET = "<long-random-hmac-secret>"
$env:PUBLIC_BASE_URL = "https://podcast.example.internal"
alembic upgrade head
```

启动（`--host` 用实际监听地址，例如 `0.0.0.0`）：

```powershell
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

写入一集演示数据（虚构嘉宾），命令会打印每位嘉宾的确认链接；令牌只在签发与重新发起时出现一次，库里只存哈希：

```powershell
python scripts/seed_demo.py
```

## 5. 测试

测试支持两种数据库后端，用例完全相同，schema 都只由同一份 Alembic 迁移创建（不使用 `Base.metadata.create_all` 旁路建表）：

1）零外部依赖（默认）：不设置 `TEST_DATABASE_URL` 时，`conftest.py` 创建临时 SQLite 文件并对它执行 `alembic upgrade head`，无需 PostgreSQL。

```powershell
Remove-Item Env:TEST_DATABASE_URL -ErrorAction SilentlyContinue
pytest -q -p no:warnings
```

本机实测（Python 3.11.9、SQLAlchemy 2.1.10、SQLite）：

```text
21 passed in 2.44s
```

2）真实 PostgreSQL 模式：设置 `TEST_DATABASE_URL` 后，测试会删除并重建该库的 `public` schema 并执行同一个 `alembic upgrade head`，只能指向专门的测试库。

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg2://app_user:changeme@db.example.internal:5432/clawhunt_2581_test"
pytest -q -p no:warnings
```

本机实测（PostgreSQL 16、Alembic 1.20.1）：

```text
21 passed in 43.75s
```

两种模式都由 `alembic/env.py` 读取 `DATABASE_URL` 执行 `0001_guest_confirmations` 迁移；`test_migrated_schema_matches_models` 断言 `alembic_version` 存在、且 inspector 列名集合与 `Base.metadata` 一致，防止迁移与模型漂移。

AC1–AC3 在零依赖模式下定向复跑：`pytest -q -p no:warnings -k "ac1 or ac2 or ac3"` 实测 `4 passed, 17 deselected in 0.75s`，输出见 `evidence/ac-offline-run.log`。

完整输出见 `evidence/offline-run.log` 与 `evidence/pg-run.log`，逐条结果见 `evidence/pytest-results.json`（`database_mode` 字段标明本次模式），AC 观测见 `evidence/ac-observations.jsonl`；重新生成对照表：

```powershell
python scripts/export_ac_evidence.py
```

## 6. 接口

### 6.1 嘉宾读取 `GET /api/mini/podcast/confirmations/{token}`

返回节目介绍、章节、剪辑版试听签名链接、三项确认结果与到期时间。

```json
{
  "confirmation_id": "0c2f...",
  "status": "pending",
  "expires_at": "2026-12-13T05:00:00+00:00",
  "responded_at": null,
  "comment": null,
  "items": [
    {"key": "summary", "label": "节目介绍", "status": "pending"},
    {"key": "chapters", "label": "章节", "status": "pending"},
    {"key": "cut_version", "label": "剪辑版本", "status": "pending"}
  ],
  "guest": {"guest_id": "6b1e...", "display_name": "林知远", "role": "guest"},
  "episode": {"episode_id": "a93d...", "title": "第 12 期：园区里的产业链", "summary": "...", "status": "guest_confirming"},
  "chapters": [{"seq": 1, "title": "开场与嘉宾介绍", "summary": "...", "start_ms": 0, "end_ms": 180000}],
  "cut": {"cut_version_id": "f70a...", "version_label": "v1", "duration_ms": 1500000, "preview_url": "https://podcast.example.internal/media/cuts/f70a.../preview?org=...&ver=v1&exp=...&sig=...", "preview_expires_at": "2026-12-06T06:00:00+00:00"}
}
```

错误：未知令牌 `404 confirmation_not_found`；已过期 `410 confirmation_expired`（同时把该记录置为 `expired`）；节目已不在 `guest_confirming`、令牌仍为 `pending` 时 `409 episode_not_confirming`。已提交过的令牌仍可读取回执（`status` 为 `confirmed` 或 `changes_requested`）。

### 6.2 嘉宾提交 `POST /api/mini/podcast/confirmations/{token}`

```json
{
  "item_results": {
    "summary": "confirmed",
    "chapters": "changes_requested",
    "cut_version": "confirmed"
  },
  "comment": "第 2 章开头请缩短 20 秒，剪辑版本改用 v2 的开场白"
}
```

三项取值只有 `confirmed` 与 `changes_requested`；任一项为 `changes_requested` 时整体判定为修改意见，`comment` 必填（至少 2 个字符）。全部确认时整体判定为确认。响应：

```json
{
  "confirmation_id": "0c2f...",
  "status": "confirmed",
  "decision": "confirm",
  "episode_status": "ready",
  "responded_at": "2026-12-06T05:10:00+00:00",
  "all_guests_confirmed": true
}
```

错误：同一令牌再次提交 `409 already_responded`；过期 `410 confirmation_expired`；节目已离开 `guest_confirming` `409 episode_not_confirming`；修改意见缺 `comment` `422 invalid_submission`。

### 6.3 管理端

两个接口都要求请求头 `X-Admin-Token` 与环境变量 `ADMIN_API_TOKEN` 一致，否则 `401 unauthorized`。

- `GET /api/admin/podcast/episodes/{id}/confirmations`：返回每位嘉宾的确认状态、到期时间、回应时间与重新发起次数。
- `POST /api/admin/podcast/episodes/{id}/confirmations/reissue`：把该节目下 `expired` 的确认重置为 `pending`，换发新令牌与到期时间，关闭对应员工提醒并写流转日志；body 可选 `{"guest_ids": ["..."]}` 限定嘉宾。没有可重发记录时 `409 reissue_rejected`，节目不在 `guest_confirming` 时同样 `409`。响应中的 `confirmation_url` 是唯一一次可取到的新链接。

### 6.4 试听签名链接 `GET /media/cuts/{cut_version_id}/preview?org=&ver=&exp=&sig=`

签名载荷包含发起租户 `org`、密钥版本 `ver` 与目标剪辑 `cut_version_id`：先从主密钥派生 `HMAC(master, "preview-key|<ver>|<org>")` 的租户子密钥，再对 `"<ver>|<org>|<cut>|<exp>"` 做 HMAC-SHA256。接口先验证签名与过期时间，再校验令牌 `org` 同时等于目标剪辑及其节目的 `org_id`，不一致返回 `403 cross_tenant_preview`；签名不符 `403 invalid_signature`，链接过期 `410 preview_link_expired`。跨租户用例见 `test_preview_cross_tenant_token_is_rejected`。

## 7. 状态机

| 触发 | 原状态 | 新状态 | 说明 |
| --- | --- | --- | --- |
| `send_guest_confirm` | `draft` | `guest_confirming` | 签发确认记录 |
| `guest_confirmed` | `guest_confirming` | `ready` | 所有确认均为 `confirmed` 时触发一次 |
| `guest_requested_changes` | `guest_confirming` | `draft` | 写入意见到流转日志 |
| `confirmation_expired` | `guest_confirming` | `guest_confirming` | 节目停留，新增员工提醒 |
| `confirmation_reissued` | `guest_confirming` | `guest_confirming` | 重新发起后记录 |

非法触发（状态不符或未注册）由 `state_machine.IllegalTransition` 拒绝，不会静默改状态。

## 8. 到期任务

```powershell
python -m app.jobs.expire_confirmations
```

扫描 `status = 'pending'` 且 `expires_at <= now()` 的确认，置为 `expired`；节目仍在 `guest_confirming` 时写 `confirmation_expired` 流转日志并为负责员工生成一条 `podcast_staff_reminders` 待办（同一确认不会重复生成），输出 JSON 统计并以 0 退出。建议每 5 分钟由调度器执行一次；任务可重复执行，已过期记录不会再次处理。

## 9. 数据与安全

- 令牌为 `secrets.token_urlsafe(32)` 生成的 32 字节随机值；数据库只存 SHA-256 十六进制哈希，且有唯一索引；明文只在签发、重新发起的响应中出现一次。
- 仓库全历史对常见平台令牌前缀与 Authorization 头字面量做过扫描，命中 0；测试日志不打印明文 token；`.env` 未入库，`.env.example` 仅列占位示例值。
- 确认记录包含 `token_hash`、`expires_at`、`status`、`item_results`（JSONB）、`comment`、`responded_at`，并受 `(episode_id, guest_id)` 唯一约束。
- 全部业务表带 `org_id`、`site_id` 与软删除 `deleted_at`；查询默认过滤软删除。
- 试听链接使用按 `org_id` 派生的子密钥签名，令牌携带 `org` 与密钥版本；`/media` 校验令牌租户与目标剪辑/节目的 `org_id` 一致，跨租户签名即使结构合法也返回 `403 cross_tenant_preview`。密钥版本便于轮换，未知版本按签名无效处理。
- 不引入任何境外数据 SDK；示例数据全部虚构，不包含真实个人信息或企业信息。

## 10. 与其他工单的对接点

- 节目状态与嘉宾名单由节目管理工单维护；当节目切换到 `guest_confirming` 时调用 `app.services.confirmations.issue_confirmations_for_episode`（同一事务内），本单负责其余链路。
- 试听音频由媒体网关存放；本单只签发签名链接并返回元数据。
- 员工提醒写入 `podcast_staff_reminders`，由工作台待办或通知工单消费。
- 小程序端通过确认令牌识别嘉宾，不依赖登录态；管理端由内部员工网关注入 `X-Admin-Token`。

## 11. 验收对照

| AC | 判据 | 测试节点 | 实测 |
| --- | --- | --- | --- |
| AC1 两位嘉宾确认后节目为 `ready` | 两位嘉宾分别提交全确认，节目状态与流转日志 | `test_ac1_two_guests_confirm_episode_ready` | `ready`，`guest_confirmed` 日志 1 条 |
| AC2 一位嘉宾提修改意见后节目回 `draft`，意见进流转日志 | 提交 `chapters=changes_requested` 与意见，查询节目状态和日志 | `test_ac2_changes_requested_returns_episode_to_draft` | `draft`，日志 `comment` 与提交一致 |
| AC3 库中无明文令牌；过期令牌返回 410 | 扫描全部字符/UUID/JSONB 列；构造过期记录后 GET 与 POST | `test_ac3a_database_has_no_plaintext_token`、`test_ac3b_expired_token_returns_410`、`test_submit_after_expiry_returns_410` | 命中 0；GET/POST 均 410，记录转 `expired`，节目未被推进 |

机器可读证据：`docs/checks/ac-evidence.log`、`evidence/pytest-results.json`、`evidence/offline-run.log`、`evidence/pg-run.log`、`evidence/preview-security-run.log`。
