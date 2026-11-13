# JobInsight 2.0

《基于 LLM 的招聘信息采集与岗位技能智能分析系统》。当前版本包含招聘 JSON 适配、SQLite、DeepSeek 结构化抽取、FastAPI、Vue 可视化、技能差距分析，以及 BOSS Manifest 批次编排、预检和安全导入。项目不包含 RAG 或复杂 Agent。

## 环境

- Windows / PowerShell
- Python 3.11（当前 `.venv` 为 3.11.9）
- `python-dotenv`（仅用于本地 `.env` 凭据加载）
- SQLite（Python `sqlite3`）

## 快速开始

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
Copy-Item .env.example .env
python scripts\build_stage_c_demo.py --database data\stage_c_demo.db
python -m unittest discover -s tests -v
```

启动 FastAPI 与 Vue：

```powershell
# 终端 1
python -m uvicorn jobinsight.api.app:app --host 127.0.0.1 --port 8000 --reload

# 终端 2
Set-Location frontend
npm ci
npm run dev
```

完整的架构、数据流程、实验结果和模块说明见
[PROJECT_OVERVIEW.md](PROJECT_OVERVIEW.md)。公开仓库只附带合成演示数据，不包含真实招聘
JSON、本地 SQLite、人工标注文件或实验结果。

在官方 Demo 许可边界内执行一次小规模真实 API 验证：

```powershell
python scripts\collect_gugudata_demo.py
```

脚本只调用 GuGuData 文档公开的固定 Demo（10 条、不可翻页），不会访问其他招聘网站，也不会规避登录、验证码、签名或 robots 限制。正式接口必须自行购买/获权并通过环境变量提供密钥，A0 未实现正式接口调用。

北京开放数据 A1 使用项目根目录 `.env` 中的 `BEIJING_OPEN_DATA_USER_KEY`，真实 URL 和密钥不会写入日志、报告或数据库。当前平台公开的旧版 JSON 地址对目标 `contentId` 实测返回 HTTP 404，因此只保留受限探针客户端，尚未启用正式 Collector：

```powershell
Copy-Item .env.example .env  # 仅在 .env 不存在时执行
# 自行填写 BEIJING_OPEN_DATA_USER_KEY 后：
python scripts\probe_beijing_api.py
```

导入已获授权的 JSON/CSV 数据：

```powershell
python scripts\import_dataset.py path\to\jobs.json `
  --source-name my_authorized_dataset `
  --source-url https://example.org/dataset `
  --license-name "CC BY 4.0" `
  --license-url https://creativecommons.org/licenses/by/4.0/
```

导入器要求填写来源和许可依据，并只接受 `confirmed`/`authorized` 状态。输入字段应使用统一 Schema 名称；缺失字段允许为空。CSV/JSON 导入是补充输入，不代表阶段 A 的 Web/API 采集已完成。

## BOSS 批次规划、预检与导入

BOSS 来源的 `license_status=pending` 会继续作为来源元数据如实保留。BOSS 的本地任务执行开关位于 `config/boss_execution.json`，不再由许可元数据自动阻断；第三方模型处理和前端展示仍分别受 `llm_processing_allowed` 与 `display_allowed` 独立限制，实际状态以 `config/data_sources.json` 为准。以下计划命令只创建独立 Manifest，不启动 Chrome/CDP、不访问网站：

```powershell
python scripts\plan_boss_batch.py `
  --batch 202611 `
  --city 上海 `
  --city-slug shanghai `
  --pages 1 `
  --max-details 5
```

第一轮映射维护在 `config/boss_occupation_mapping.json`。每个关键词、城市和批次拥有独立目录与 `manifest.json`、`jobs.json`、`details.json` 路径；默认拒绝覆盖已有任务文件，不使用上游 `--merge` 跨任务合并。

查看某个任务未来将执行的命令（仍然只是离线预览）：

```powershell
jobinsight-collect boss-live `
  --manifest data\raw\boss\202611\shanghai_python\manifest.json
```

对 synthetic JSON 执行只读预检并保存机器可读报告：

```powershell
jobinsight-collect boss-adapt `
  --input-kind synthetic `
  --list tests\fixtures\boss_jobs_synthetic.json `
  --details tests\fixtures\boss_details_synthetic.json `
  --occupation 软件开发 `
  --planned-details 2 `
  --validate-only `
  --validation-report results\boss_preflight.json
```

真实平台 JSON 必须使用 `--input-kind platform`，并通过 Manifest 或 `--occupation` 提供标准职业。只读预检不会写数据库：

```powershell
jobinsight-collect boss-adapt `
  --input-kind platform `
  --manifest data\raw\boss\202611\shanghai_python\manifest.json `
  --validate-only `
  --validation-report results\boss_preflight_202611_shanghai_python.json
```

显式导入已有 JSON 的命令为：

```powershell
jobinsight-collect boss-adapt `
  --input-kind platform `
  --manifest data\raw\boss\202611\shanghai_python\manifest.json `
  --database data\jobinsight.db
```

导入前会先在临时副本演练 Schema 迁移、创建 SQLite 安全备份并检查正式目标库 Schema。预检失败时不会进入数据库准备或导入。来源的 pending、数据集类型、LLM 禁止和展示禁止状态会原样登记到 `data_sources`。

顺序处理整个批次：

```powershell
# 只预览计划动作
jobinsight-collect boss-batch --batch 202611 --dry-run `
  --report results\boss_batch_202611_dry_run.json

# 只预检已有 JSON；缺少输出的任务会跳过，不启动采集
jobinsight-collect boss-batch --batch 202611 --validate-only `
  --report results\boss_batch_202611_validation.json

# 只导入已有且预检通过的 JSON
jobinsight-collect boss-batch --batch 202611 --import-only `
  --database data\jobinsight.db `
  --report results\boss_batch_202611_import.json
```

完整模式会严格按 Manifest 顺序逐项执行“缺失输出的采集 → 预检 → 导入”。存在 `jobs.json` 时，无论 Manifest 是否仍为 `planned`，都不会重复采集或覆盖文件。中断/失败且没有输出的任务必须显式指定 `--resume`。遇到登录失效、验证码、HTTP 403/429 或明确风控信息时，批次停止后续在线动作并记录错误，不会尝试规避：

```powershell
jobinsight-collect boss-batch --batch 202611 --resume --limit-tasks 1 `
  --database data\jobinsight.db `
  --report results\boss_batch_202611_resume.json
```

单任务在线入口仍要求显式 `--execute`，并拒绝覆盖任何已有输出：

```powershell
jobinsight-collect boss-live `
  --manifest data\raw\boss\202611\shanghai_java\manifest.json `
  --execute
```

正式库 Schema 只能先在临时备份副本演练：

```powershell
python scripts\rehearse_schema_migration.py --database data\jobinsight.db
```

演练使用 SQLite backup API，只迁移临时副本，并检查计数、业务字段、唯一约束、索引、完整性和外键；不会迁移正式文件。

## 目录

```text
backend/jobinsight/       Python 核心包
  collectors/            Collector 接口、HTTP Demo、北京安全探针、CSV/JSON 导入器
config/                   配置样例和数据源登记
data/raw/                 原始响应快照（A0 小样本）
data/processed/           规范化快照（A0 小样本）
data/synthetic/           可公开复现的合成演示数据
experiments/              方法对比实验源码（不含实验结果）
frontend/                 Vue 3 + TypeScript 可视化与就业建议页面
scripts/                  初始化、采集和导入命令
tests/                    标准库 unittest 自动化测试
```

## 合规原则

1. 页面能打开不等于允许自动采集。
2. 数据源必须登记真实许可状态；BOSS 的本地任务执行与许可元数据分离，第三方 LLM 和公开展示仍按各自策略字段独立限制。
3. 不绕过验证码、登录、访问控制、签名、付费或限流。
4. 原始数据、规范化数据、发布日期和采集日期分别保留。
5. 不从岗位名称推测薪资、学历或行业；“面议”保持原文，数值字段为 `NULL`。

项目全景说明和已完成实验的正式指标见 [PROJECT_OVERVIEW.md](PROJECT_OVERVIEW.md)。

