# JobInsight 项目全景说明

> 面向未参与开发、但需要撰写课程报告或准备汇报材料的组员。本文只描述仓库中已经实现并可由代码、配置或测试验证的内容；规划项会明确标记为“后续建议”。

## 1. 项目概述

### 1.1 项目名称与背景

JobInsight 是一个“招聘数据采集、治理、结构化抽取、统计分析与就业建议”一体化课程项目。招聘网站提供的大量岗位信息主要以自然语言存在，同一个要求可能有不同写法，例如“统招本科”“本科及以上”“Bachelor's degree or above”；技能也会同时出现缩写、别名、宽泛职责和普通性格描述。直接统计这些原文会造成类别碎片化，单纯依靠关键词又难以理解复杂语义。

项目希望解决四类实际问题：

1. 将来源不同、字段结构不同的岗位数据整理成稳定的数据模型。
2. 保留原始岗位信息的同时，得到可统计的学历、经验、专业技能、软技能和证书字段。
3. 用确定性规则控制清洗、标准化和来源权限，用大模型处理较复杂的自然语言抽取。
4. 通过 API 和可视化页面把数据转化为岗位查询、技能统计和个人学习建议。

面向的主要使用者是课程研究人员、需要了解岗位需求的学生，以及负责实验报告和展示材料的项目组员。当前系统是本地研究与演示系统，不是面向公众运营的招聘平台。

在数据管线之上，当前版本还实现了面向个人的职业工作台：账号与个人档案、简历上传与岗位匹配、技能关联分析、检索增强岗位问答、可选的 AI 学习建议与学习资源目录、学习计划、数据质量评估，以及由 DeepSeek 调度的有界采集 Agent。这些功能的实现范围与边界见 2.8–2.15；其中尚未实现的部分会明确标注。

当前本地研究库（不随 GitHub 仓库发布）包含 238 条岗位，其中 74 条为 `full_jd`、164 条为 `list_only`，覆盖 8 个职业类别；74 条完整 JD 已完成 F1 清洗、F2 v2 抽取和 F3 规则标准化。公开仓库只保留合成数据与重建脚本，避免发布真实岗位文本和本地数据库。

### 1.2 整体解决思路

系统不把所有任务都交给大模型，而是分层处理：

- 来源、任务状态、去重、清洗、学历归类和技能标准化使用确定性代码，便于复现和审计。
- JD 中复杂语义的结构化抽取使用 DeepSeek，并要求 JSON 输出和原文落地校验。
- 原始岗位、清洗文本、模型抽取和标准化结果分别存储，避免加工结果覆盖证据。
- API 只查询当前用途允许展示的数据，前端不直接读取本地 JSON 或数据库文件。
- 通过人工 Ground Truth 对传统规则与 DeepSeek 进行同样本、同字段的量化比较。

## 2. 已实现的系统功能

### 2.1 招聘数据采集与批次编排

项目内置 MIT 许可的 `boss-zhipin-scraper v2.4.0`，核心上游逻辑位于 `collectors/boss-zhipin-scraper/`。它通过 Chrome CDP 连接用户自行登录的浏览器，获取岗位列表和详情，并以 `job_id` 关联两类 JSON。JobInsight 没有重新开发一套 BOSS 爬虫，也没有加入验证码破解、指纹伪造、代理池或访问限制绕过。

JobInsight 在上游采集器外增加了工程编排层：

- Manifest 描述关键词、城市、页数、详情数和独立输出目录。
- `boss-live` 负责单任务预览或显式执行。
- `boss-adapt` 对现有 JSON 做解析、关联、质量预检和导入。
- `boss-batch` 顺序处理任务，支持 dry-run、validate-only、import-only、resume 和任务数量限制。
- 已存在 `jobs.json` 时不重复采集或覆盖；遇到登录失效、验证码、403、429 等明确限制时停止在线动作并记录错误。

数据来源的许可元数据与本地任务执行开关是两套职责。`license_status` 会如实保留；第三方模型处理和前端展示分别由 `llm_processing_allowed`、`display_allowed` 控制。

### 2.2 JSON 适配、持久化与数据保护

`BossZhipinJSONCollector` 读取上游原生列表和详情 JSON，通过 `job_id` 合并，将岗位映射到统一 `JobRecord`。岗位区分：

- `full_jd`：存在可用的完整岗位描述。
- `list_only`：只有列表页信息，不强制进入 LLM 抽取。

SQLite 使用 `source + job_id` 作为岗位唯一约束。质量感知 upsert 会保留更完整的数据，避免已有 `full_jd` 被后续 `list_only` 降级覆盖。导入前可以在副本演练 Schema，创建备份并检查完整性、外键、索引和唯一约束。

主要数据表如下：

| 表 | 作用 |
| --- | --- |
| `data_sources` | 保存来源、许可状态、数据集类型及采集/LLM/展示开关 |
| `collection_runs` | 记录采集或导入任务的状态、数量和错误 |
| `raw_jobs` | 保存经过来源追溯的原始载荷，按内容指纹去重 |
| `jobs` | 统一岗位业务表，`source + job_id` 唯一 |
| `cleaned_job_descriptions` | 保存独立清洗结果，不覆盖原始 JD |
| `job_extractions` | 保存模型、Prompt 版本、状态、结构化字段和 Token |
| `normalized_education` | 保存原始学历和确定性标准类别 |
| `normalized_skills` | 保存 F3 技能标准化、分类、质量状态和依据 |

### 2.3 JD 确定性清洗

F1 清洗代码位于 `backend/jobinsight/quality/jd_cleaning.py`。处理包括：

- Unicode NFKC 规范化、换行统一、零宽字符和控制字符清理。
- HTML、script、style、页面导航和常见登录/验证码噪声清理。
- 重复段落和重复行检测。
- 手机、固话、邮箱、微信、QQ 等明确联系方式的标记替换。
- 空文本、过短、疑似截断、异常字符和高重复率质量标记。

清洗是确定性的，不调用 LLM，不补写职责，也不改写岗位语义。原始 `jobs.job_description` 和 `raw_jobs` 保留不变，清洗结果作为派生数据保存。

### 2.4 DeepSeek 结构化抽取

`DeepSeekClient` 使用 DeepSeek 的 OpenAI 兼容 Chat Completions 接口，默认模型请求名为 `deepseek-chat`，支持超时、有限重试、JSON response format 和 Token 统计。密钥只从本地 `.env` 的 `DEEPSEEK_API_KEY` 读取，不写日志；缺少密钥时给出明确错误，不影响离线测试。

`JobExtractor` 抽取以下既有字段：

- `education`
- `experience_years_min`
- `professional_skills`
- `soft_skills`
- `certificates`
- `input_quality`

真实 JD 的 F2 v2 流程只把 `cleaned_jd` 和抽取指令发给模型，不发送公司名称、招聘者信息、安全上下文字段或原始 JD，也不会退回原始 JD 作为后备输入。Prompt 要求具体技术名称分别保留、职责与技能区分、普通性格描述不强行归为软技能。返回值经过字段集合、类型、年限证据、去重和原文子串校验后才写入 `job_extractions`。

数据库唯一约束 `source + job_id + model_requested + prompt_version` 使不同 Prompt 版本能够并存；成功记录可跳过，失败记录可重试，单条失败不会中断整个批次。

### 2.5 学历与技能标准化

学历标准化使用 `stage_g2_1_education_v1` 确定性规则，将原始表达归入：学历不限、大专、本科、硕士、博士、其他、未标注。规则支持常见中英文写法；“985、211、双一流”等只有院校层次、没有明确最低学历的信息不会被猜成某一学历。原始学历仍可在岗位详情查看。

F3 技能标准化使用 `config/skill_normalization.json`：

- 用别名表统一大小写、拼写和明确同义写法，例如 `js` 到 `JavaScript`。
- 保留 Python、FastAPI、Django、PostgreSQL 等不同技术，不做不可靠的上位概念合并。
- 按编程语言、开发框架、数据库与数据技术、开发运维工具、专业软件、业务专业能力、行业知识与标准、软技能等分类。
- 过滤福利、整句职责和普通性格噪声。
- 对模糊、过宽或未分类技能保留原文并标记 `needs_review`，而不是静默丢弃。
- 同一岗位同一标准技能只计一次，技能频率表示“出现该技能的不同岗位数”。

### 2.6 FastAPI 查询与统计

FastAPI 位于 `backend/jobinsight/api/`，面向岗位库与职业工作台的路由分布在 `api/app.py`、`insight/api.py` 与 `career/` 下的模块中。已实现：

- 岗位与统计：`/api/health`、`/api/jobs`、`/api/jobs/{job_id}`，以及 `/api/analytics/` 下的 `overview`、`skills`、`skill-categories`、`skills-by-occupation`、`skill-coverage`、`education`、`experience`、`occupations`、`skill-demand`。
- 就业建议：`POST /api/career/advice`（本地差距分析，可选 AI 建议）。
- 洞察：`/api/insight/market`、`/api/insight/associations`、`/api/insight/ask`、`/api/insight/quality`、`/api/insight/reviews`（GET/PUT 人工复核）。
- 简历与目标：`/api/resume/parse/{kind}`、`/api/resume/postings/{kind}`、`/api/resume/target`、`/api/resume/match`、`/api/resume/compare-list`。
- 学习资源：`/api/learning/library`、`/api/learning/resources`。
- 采集实验：`/api/studio/replay`、`/api/studio/agent`（GET/POST）。
- 账号与档案：`/api/auth/*`、`/api/users/me`、`/api/profile`、`/api/profile/skills`、`/api/profile/options`、`/api/profile/experiences`、`/api/profile/embeddings/refresh`。
- 评估与计划：`/api/assessment-jobs`、`/api/assessments*`、`/api/career-plans*`、`/api/learning-tasks/{task_id}`、`/api/career-records/{kind}/{id}`（含删除预览与删除）。

统计由 SQLite 查询产生，不硬编码图表数字。响应携带 `dataset_type`、`is_demo` 和来源信息。岗位与统计只使用 `display_allowed=1` 的来源；发送给第三方模型前还会检查 `llm_processing_allowed`。同一岗位有多个成功抽取版本时，服务会按明确优先级选择一个最新有效版本，避免重复统计。

### 2.7 Vue 可视化与智能就业建议

前端采用 Vue 3、TypeScript、Vite、Axios 和 Vue Router，页面包括：

1. 数据概览：收录岗位、可匹配岗位、已识别技能、月薪中位数、各职业方向薪资区间与岗位量、专业/软技能需求排行、学历/经验/技能类别分布和各方向 Top 技能。
2. 岗位库：关键词（可选千问混合检索）、城市、学历、来源、可评估、完整 JD、应届、技能、排序和分页，筛选条件同步到地址栏。
3. 岗位详情：原始字段、清洗后的 JD、证据化技能、学历/经验标注冲突和待复核项。
4. 技能关联：选择技能后查看共现岗位数、条件占比与 lift，配合关系图和关联岗位列表，并可跳转学习资源。
5. 岗位问答：自然语言提问，展示问题解析出的条件、命中的统计范围、答案摘要、匹配岗位引文和检索得分；可选 DeepSeek 从给定引文中做抽取式核对。
6. 简历匹配：上传/粘贴简历，核对抽取技能，匹配单个岗位或岗位表（CSV/JSON），查看加权覆盖率、技能差距、同类岗位共现与学习资源。
7. 就业建议：选择数据库中的职业，输入已掌握技能，查看匹配技能、未声明掌握的技能项、岗位频次和分类 Top 20；可选择用 DeepSeek 生成学习建议。
8. 技能评估、学习计划、个人档案、登录/注册：见 2.8 与 2.12。
9. 采集实验室：规则实验（含合成 HTTP 接口的策略对比）与 Agent 调度（见 2.15）。
10. 数据质量：来源汇总结算、冲突与待复核队列、按账号保存的人工复核意见、检索评测与对比实验指标。

就业建议首先运行本地确定性差距分析。用户可以选择不调用 AI；请求 AI 时才由 `CareerAdvisor` 使用 DeepSeek 生成学习概述、优先项、步骤和练习项目。缺少 API Key、来源不允许模型处理、远程未登录且没有个人密钥、或请求失败时，页面仍保留规则分析结果。用户输入的技能不会持久化。

界面采用侧边栏分组导航与 `ji-*` 设计类（`frontend/src/system.css`），部分早期页面仍沿用 `workspace`/`panel` 样式；图表以自定义 SVG/CSS 实现，`EChart.vue` 组件目前未被页面引用。

### 2.8 账号与个人档案

账号、会话、档案、评估、计划和复核意见存储在岗位库旁的独立 `<库名>.career.db` 中，与岗位主库分离。

- 注册、登录、登出与当前用户查询；密码使用 scrypt 加盐哈希，令牌只保存 SHA-256 摘要，有效期 24 小时。
- 前端将令牌与个人 DeepSeek 密钥保存在 `sessionStorage`（同源脚本可访问，关闭标签页后清除）。
- 个人档案包含学历、专业、经验区间、薪资区间、期望城市/岗位/行业，以及技能列表与证书/实习/项目经历；选项来自当前可展示岗位库。
- 档案或技能变更会清除旧的档案向量；需要时手动调用 `POST /api/profile/embeddings/refresh` 使用千问 embedding 更新。档案向量目前只存储，不参与岗位排序。
- 发送给 DeepSeek 前，规划上下文中的档案、技能和经历文本会先对邮箱、手机号、URL、密钥样字符串做脱敏替换，经历说明截断为每条最多 1200 字、最多 30 条。

尚未实现：修改密码、找回密码、注销账号、登录失败限流。

### 2.9 简历上传与岗位匹配

简历读取在服务端内存和临时子进程中完成，不写入数据库，也不发送给大模型（读取与匹配均可用适配器或用户手动粘贴文字替代）。

- 支持 PDF（最多 8 页，其中最多 4 页扫描页可走 OCR）、DOCX、TXT、Markdown 和常见图片；文件上限 8 MB、文字上限 8 万字符。
- 图片和扫描页使用 Windows 自带 OCR（`insight/windows_ocr.ps1`），非 Windows 环境会返回 `ocr_unavailable`；PDF 文字层、DOCX 等不依赖 OCR。
- 解析进程有超时与并发限制（同时最多 2 份），PDF 解析库不可用时给出明确错误。
- 技能识别基于 `config/skill_normalization.json` 别名、内置扩展词典与软技能集合；按行保留证据，排除“正在学习/不熟悉/目标技能”等否定或学习计划语境，并对联系方式先脱敏。
- 匹配算法：专业技能每项权重 2 分、通用能力 1 分，计算加权覆盖率；学历与经验作为独立对照项，不做静默淘汰。结果包含已匹配/未匹配技能、同类岗位共现频次与学习资源。
- 批量岗位表支持 CSV/JSON 模板，单批最多 100 条、512 KB；至少需要岗位名称与岗位要求，跳过未找到要求或重复记录；自定义岗位不写入公共岗位库。
- 评估记录保存目标岗位快照与用户当时填写的技能，不保存简历原文；自定义岗位仅支持本地学习计划。

尚未实现：非 Windows OCR、基于城市/薪资/学历偏好的可选排序或过滤、简历版本保存、LLM 抽取简历。

### 2.10 技能关联分析

`/api/insight/associations` 对指定职业范围（可选）或全库中含可核验技能的岗位计算：

- 选中技能（或默认最高频专业技能）的岗位数与各关联技能共现数；
- 条件占比 `n(A∩B)/n(A)` 与 lift `n(A∩B)·N / (n(A)·n(B))`；
- 同一岗位重复技能只计一次；返回关系图数据与关联岗位卡片列表。

这是描述性共现指标，不表示因果或技能先修关系；样本较少时容易波动。当前关联岗位列表未分页。

### 2.11 检索增强岗位问答（RAG）

`/api/insight/ask` 是本地抽取式问答：

1. `insight/question.py` 解析问题中的技能、城市、学历、经验、薪资区间及对比/分布等意图，拒绝不支持的薪资口径（如年薪、日薪）、矛盾区间和极值问题。
2. 检索层 `insight/index.py` 建立中文二元组与英文词项的 BM25 + TF-IDF 向量空间索引，按 RRF 融合排序；索引按内容摘要增量更新并缓存在个人侧 `<库名>.career.db` 中，不保存问题、简历或明文 JD。
3. 结构化过滤先限定可展示且可核验的岗位集合，再在范围内计算分布或列出引文；回答展示统计分母、引文原文片段、技能与检索分数。
4. 可选 DeepSeek 增强：模型只能在给定引文范围内做抽取式核对输出，必须满足 Schema 且内容需在引文中可定位；失败或未配置时保留本地回答。

说明：这属于基于词项检索的检索增强问答（BM25/TF-IDF + RRF），不是向量嵌入检索，也不是自由生成式 RAG。千问 embedding 仅用于 `/api/jobs?hybrid=1` 的岗位搜索重排与档案向量存储。

### 2.12 学习建议、学习资源与学习计划

- 学习资源目录 `config/learning_resources.json` 收录人工整理的课程与文档资源，覆盖常见技能；链接仅允许白名单 HTTPS 域名，未收录技能回退到 B 站搜索链接。页面提供按频道/关键词搜索与分页。
- 就业建议和简历差距中的学习资源来自同一目录；本地练习建议基于岗位技能缺口生成可执行步骤与验收标准。
- 学习计划支持本地生成（按未匹配技能和每周可投入时间安排任务）和 DeepSeek 生成；计划包含阶段、任务、优先级、预计小时、推荐理由、交付物和验收标准。
- 支持勾选任务状态并统计进度；支持整体重新生成或选中一段文字局部修订，保留修订历史；任务每次生成都会重新附带资源目录匹配的链接，不采纳模型生成的网址。
- 生成/修订必须提供个人 DeepSeek 密钥并放在 `X-DeepSeek-API-Key` 请求头中，不存入后端；来源未授权模型处理时拒绝生成。

尚未实现：修订版本回滚、ICS 导出、资源链接自动巡检、学习时长统计。

### 2.13 数据质量评估

`GET /api/insight/quality` 汇总：来源许可与展示状态、采集批次统计、保留/可评估/有效月薪漏斗、学历/经验/清洗/技能冲突数量、模型与 Prompt 版本分布、Token 消耗；若存在可展示的 BOSS 来源且本地有 `reports/` 冻结产物，则附加对比实验基准。`GET/PUT /api/insight/reviews` 按内容摘要生成复核队列，冲突或证据变化后原复核自动失效，复核意见按账号隔离保存。

检索评测 `evaluation.retrieval_check` 在合成演示库使用内置标注、或本地冻结标注（若有）计算 Hit@k 与 MRR；未授权数据不进入评测输出。公开仓库不含 `reports/` 与真实标注，因此公开展示环境通常只看到来源与冲突统计。

### 2.14 数据可视化与前端结构

- `frontend/src/App.vue` 提供侧边栏分组、登录态恢复、路由标题和移动端布局；`system.css` 定义新工作台样式。
- 图表组件包括分布条形卡（`DistributionCard.vue`）、职业薪资区间/岗位量对比、技能排行条和技能关联关系图（SVG/CSS 实现）。
- 前端辅助逻辑（技能覆盖、计划进度、修订选择、密钥存储等）有独立 Node 单元测试，`npm run test:unit` 不依赖浏览器。

### 2.15 LLM Agent 自动化采集

`POST /api/studio/agent`（仅本机回环客户端可用）由 DeepSeek 在每轮从服务端提供的动作列表中选择下一步；最多 4 轮、预算 1–16，每次运行前必须在界面勾选费用确认，失败不自动重试模型。

- 模型只能看到任务类型、匿名编号、组别、已有详情数、本次命中数、剩余预算和历史汇总数字，不能指定 URL、文件路径或数据库写入。
- 来源一：BOSS 公开首页（先核对 robots，只读公开首页与最多 3 条无参数详情；重定向、验证、限流或非预期响应即停止；样本仅写入 `data/raw/boss_public/<批次号>/`，需用 `scripts/import_boss_public.py` 预检后显式导入）。
- 来源二：已有 BOSS 本地导出批次（用 Manifest 与预检核验，只读比对主库，不联网）。
- 来源三：合成 HTTP 数据（本机服务，可模拟 503/429，用于复现实验）。
- 公开首页与本地批次结果在临时数据库核对，不自动写入主库；演示模式禁用真实来源并剥离密钥。
- 采集 Agent 依赖服务端 `DEEPSEEK_API_KEY`，不接受个人请求头密钥；公开公网部署时应关闭或隐藏该入口。

## 3. 整体技术架构

### 3.1 技术栈

| 层次 | 技术 | 职责 |
| --- | --- | --- |
| 采集与适配 | Python、内置 boss-zhipin-scraper、Chrome CDP、公开首页只读采集 | 获取/读取岗位列表与详情，输出原生 JSON 或待审快照 |
| 后端 | Python 3.11、FastAPI、Pydantic | 数据治理、业务服务、账号与工作台、校验和 HTTP API |
| 数据库 | SQLite（岗位主库）+ `<库名>.career.db`（个人侧库，WAL） | 来源追溯、岗位、清洗、抽取、标准化、账号、评估、计划、索引与复核 |
| LLM | DeepSeek Chat Completions（可选） | 复杂 JD 抽取、就业建议、计划生成与修订、问答引文核对、采集 Agent 调度 |
| 向量（可选） | 千问 `text-embedding-v4` | 岗位混合搜索重排、档案向量刷新 |
| 前端 | Vue 3、TypeScript、Vite、Axios、Vue Router | 查询、详情、自定义 SVG/CSS 图表和工作台交互 |
| 文档解析 | pypdfium2、defusedxml、Windows OCR（PowerShell） | 简历与岗位表读取；OCR 仅在 Windows 可用 |
| 测试 | Python `unittest`、Node test、Mock | 离线回归、API、流程和前端辅助逻辑验证 |

### 3.2 架构图

```mermaid
flowchart LR
    U[用户/研究人员] --> V[Vue 3 前端]
    V -->|Axios / JSON| A[FastAPI]
    A --> S[Service 与工作台层]
    S --> D[(岗位主库 SQLite)]
    S --> PDB[(个人侧 career.db)]
    S --> C[职业差距规则分析]
    C -.按请求且获授权.-> L[DeepSeek API]
    S -.可选.-> L
    S -.可选.-> QW[千问向量 API]

    B[内置 BOSS 采集器 / 公开首页只读采集] --> J[原生 jobs/details JSON 或待审快照]
    J --> P[适配与质量预检]
    P --> D
    D --> Q[F1 JD 清洗]
    Q --> D
    Q -.获授权后.-> E[F2 结构化抽取]
    E --> D
    D --> N[F3 技能/学历标准化]
    N --> D
```

个人工作台数据（账号、档案、评估、学习计划、复核、检索索引）存放在独立的 `career.db`，不写回岗位主库；简历原文只存在于服务端内存与临时子进程，不进入任何数据库。

前端从不直接读 JSON 或 SQLite；后端从不把 API Key 返回给前端。数据源策略在数据库和配置中保留，展示与第三方模型处理分别判断。

## 4. 核心业务流程

```mermaid
flowchart TD
    M[Manifest 或已有 JSON] --> K{输出是否已存在}
    K -->|不存在且显式执行| C[顺序调用内置采集器]
    K -->|已存在| V[JSON 质量预检]
    C --> V
    V -->|失败| R[记录问题并停止导入]
    V -->|通过| I[备份/Schema 检查/幂等导入]
    I --> J[(jobs 与 raw_jobs)]
    J --> F[F1 确定性清洗与脱敏]
    F --> CJ[(cleaned_job_descriptions)]
    CJ --> X[F2 DeepSeek JSON 抽取]
    X --> EX[(job_extractions)]
    EX --> SN[F3 技能标准化]
    EX --> EN[学历标准化]
    SN --> NS[(normalized_skills)]
    EN --> NE[(normalized_education)]
    J --> API[FastAPI Service 查询]
    EX --> API
    NS --> API
    NE --> API
    API --> UI[Vue 页面与自定义图表]
```

各阶段的证据边界如下：

- 原始层记录来源和采集批次，不把测试数据冒充真实岗位。
- 清洗层只删除可确定的噪声并脱敏，不生成新岗位要求。
- 抽取层只接受清洗文本，输出必须满足 Schema 和原文证据校验。
- 标准化层统一统计口径，同时保留原始模型词项和待复核项。
- 展示层按来源用途权限过滤，并明确数据集类型与样本量。

## 5. 核心技术与实现原理

### 5.1 传统规则方法

项目中的规则方法主要用于可确定、需要强可解释性的任务：

- 正则识别联系方式、HTML/脚本噪声和经验年限表达。
- 关键词和模式将中英文学历表达归入固定类别。
- 技能词典、别名映射和精确边界完成技能标准化、分类与去重。
- 唯一约束、内容指纹和质量比较保证幂等与 `full_jd` 防降级。
- 对比实验中的传统基线从相同 JD 独立抽取学历、经验和技能，没有读取 F2 预测充当规则结果。

规则方法速度快、输出稳定、错误原因容易定位，但词典覆盖有限，面对隐含、复合或上下文相关表达容易漏提或误匹配。

### 5.2 DeepSeek 方法

DeepSeek 更适合从自然语言中理解“哪一段是要求、哪一段是职责、哪一项是具体技能”。系统通过低温度 JSON 请求、固定 Prompt、严格字段集合和 Pydantic/等价校验降低自由输出的不确定性。F2 v2 还要求抽取内容必须能在 `cleaned_jd` 中找到原文依据。

大模型的优势是复杂语义和跨职业适应性；局限是耗时、Token 成本、可能漏提或过度抽取，以及技能粒度可能与人工标准不一致。因此模型输出不是 Ground Truth，也不能直接覆盖原始岗位。

### 5.3 已实现的规则与 LLM 协同

当前代码已经实现：

1. 确定性清洗和直接联系方式脱敏。
2. 来源用途判断后才允许发送清洗 JD。
3. DeepSeek 负责复杂结构化抽取。
4. 原文落地和 Schema 校验。
5. F3 对模型技能做别名统一、分类、过滤和待复核标记。
6. API 优先读取稳定版本并按岗位去重统计。

“将传统预测与 LLM 预测自动做字段级冲突裁决，并进入完整人工审核工作台”目前尚未实现，是后续建议，不应在报告中写成现有功能。

## 6. 传统规则与 DeepSeek 对比实验

### 6.1 实验设计

正式实验使用 24 条真实招聘 JD，覆盖 8 个职业类别，每类 3 条。传统规则和 DeepSeek 使用完全相同的 JD。学历和经验按多分类任务评价，专业技能和软技能按多标签集合任务评价。

人工复核的 Ground Truth 用于提供独立评价基准；它不是由任一方法的输出直接复制而来。本轮计算复用了历史 `stage_f2_real_v2` DeepSeek 结果，没有重新调用模型。

指标含义：

- Accuracy：分类正确的样本占全部样本的比例。
- Precision：被方法抽取出的内容中有多少是正确的。
- Recall：人工标准中的内容有多少被方法找回。
- F1：Precision 与 Recall 的调和平均。
- Micro F1：先汇总所有样本的 TP/FP/FN，更受高频技能影响。
- Macro F1：先逐样本或逐类别计算再平均，更强调各样本/类别的均衡表现。

### 6.2 正式结果

| 任务 | 传统规则 | DeepSeek | 本实验表现更好者 |
| --- | ---: | ---: | --- |
| 学历 Accuracy | 87.50% | 91.67% | DeepSeek |
| 学历 Macro F1 | 61.38% | 74.46% | DeepSeek |
| 经验 Accuracy | 58.33% | 33.33% | 传统规则 |
| 经验 Macro F1 | 61.63% | 12.50% | 传统规则 |
| 专业技能 Micro F1 | 32.93% | 40.77% | DeepSeek |
| 软技能 Micro F1 | 50.67% | 49.06% | 传统规则 |
| 合并技能 Micro F1 | 36.23% | 42.37% | DeepSeek |

效率数据：

| 指标 | 传统规则 | DeepSeek |
| --- | ---: | ---: |
| 平均处理时间 | 2.448 ms/条 | 1166.667 ms/条 |
| 平均 Token | 不适用 | 1071.92/条 |
| 总 Token | 不适用 | 25726 |
| API 成本 | 不适用 | 未统计 |

DeepSeek 的耗时和 Token 来自历史 F2 调用记录，本次比较阶段只是读取冻结结果，没有用文件读取时间冒充模型推理时间，也没有重新发起调用。API 成本缺少冻结价格与计费口径，因此没有估算。

### 6.3 结果解释与典型现象

- 学历：DeepSeek 对复合自然语言的最低门槛理解更好。例如原文同时出现“本科”和“条件优秀可放宽到大专”时，简单最低关键词规则可能与人工判断不一致。
- 经验：传统规则明显更好。F2 Schema 主要保存 `experience_years_min`，对“应届生、实习、经验不限”等非数字类别表达能力不足。
- 专业技能：DeepSeek Recall 和 F1 更高，能发现词典外的业务能力；传统方法 Precision 更高但漏提较多。
- 软技能：传统规则 F1 略高，说明边界明确的小词典在该样本上稳定；DeepSeek Recall 略高，但会出现粒度或类别不一致。
- 错误既可能来自规则关键词漏提/误匹配，也可能来自 LLM 漏提、过度抽取或与 Ground Truth 的标准粒度不同。

该实验只有 24 条分层样本，能够支持课程中的方法对比，但不能直接推广为整个招聘市场或所有 JD 的普遍性能结论。

## 7. 项目完成情况与特点

### 7.1 已完成

- 内置开源 BOSS 采集器及许可证、版权声明保留。
- Manifest 单任务/批次编排、预检、恢复、独立输出和访问限制停止策略。
- 原生 JSON 适配、岗位详情关联、幂等 SQLite 导入和完整 JD 保护。
- JD 清洗、网页噪声处理、直接联系方式脱敏和质量标记。
- DeepSeek 多职业结构化抽取、重试、错误隔离、Token 与版本记录。
- 学历和技能确定性标准化，未知/模糊技能保留待复核。
- FastAPI 岗位/统计/就业建议接口。
- Vue 数据概览、岗位库、详情、技能关联、岗位问答、简历匹配、就业建议、技能评估、学习计划、个人档案、采集实验室和数据质量页面。
- 账号与个人档案、个性化评估、学习计划生成/修订/进度跟踪。
- 简历上传解析（内存处理、不落库）、加权匹配与批量岗位表对比。
- BM25 + TF-IDF 检索增强岗位问答，带统计范围、引文和可选模型引文核对。
- 学习资源目录与本地练习建议；可选的 AI 学习建议与计划修订。
- 数据来源/冲突/复核队列/检索评测的数据质量评估。
- 由 DeepSeek 调度的有界采集 Agent（BOSS 公开首页、本地批次、合成 HTTP）。
- 规则与 DeepSeek 的同样本对比、人工 Ground Truth 和可重复指标计算。
- Python 与前端自动化测试。

### 7.2 项目特点

- 证据分层：原始、清洗、抽取、标准化互不覆盖。
- 可追溯：稳定使用 `source + job_id`，模型结果保留模型和 Prompt 版本。
- 可复现：规则版本、固定样本、人工 Ground Truth 和独立验证脚本共同约束实验。
- 方法协同：规则处理确定性边界，LLM 处理复杂语义，再由规则做标准化和落地校验。
- 权限分离：采集、第三方模型处理和展示是三个独立控制面。
- 隐私边界：简历原文不落库不送模型；个人数据与岗位主库分离；发送给模型的档案文本先脱敏。
- 成本与安全边界：Agent 仅有界调度且仅本机可用；AI 功能按请求计费并需显式确认或密钥。

## 8. 局限性与改进方向

### 8.1 当前限制

- 对比实验只有 24 条样本，真实本地数据也集中于单城市和有限采集批次。
- F3 技能词典仍有限，职业业务能力的别名与层级关系尚不完整。
- `experience_years_min` 不能完整表达实习、应届、经验不限和复杂条件。
- LLM 仍可能漏提、过度抽取，或使用与人工标准不同的技能粒度。
- BOSS 来源的 `license_status` 仍为 `pending`；当前本地配置中的处理/展示确认不能推导为通用公开再发布许可。
- GitHub 仓库不包含真实岗位、数据库、人工标注和实验报告；新克隆默认只能重建合成演示库。
- 岗位问答是基于词项检索（BM25/TF-IDF + RRF）的抽取式 RAG，不是向量嵌入检索或自由生成；档案向量目前只存储、未参与岗位排序。
- 技能关联岗位列表未分页；数据质量接口与人工复核队列每次请求全量重算，大规模库下需要缓存。
- 简历 OCR 仅支持 Windows；Linux 容器中图片与扫描 PDF 无法识别。
- 账号体系尚无修改密码、找回密码、注销账号和登录失败限流；令牌保存在 `sessionStorage`。
- 公网演示已提供 `scripts/serve_public.py`（仅合成演示库、强制演示模式、校验允许的 Host）、`Dockerfile`、`docker-compose.yml` 与 `deploy/` 反向代理示例；仓库尚无 CI、自动证书和托管平台配置，本机启动器 `run_local.py` 仍只监听回环地址，采集 Agent 仅允许本机访问，尚无访问限流。
- 部分历史测试依赖本地未入库的 `data/processed/`、`reports/` 等文件，缺少时会自动跳过。

### 8.2 后续建议（尚未实现）

- 扩大已授权数据的城市、职业和时间范围，重复实验并报告置信区间。
- 将经验字段扩展为数值门槛与语义类别并存，同时保持向后兼容。
- 完善技能本体、别名审核和跨职业分类，但避免未经验证的模糊合并。
- 在人工复核队列基础上增加跨账号共享意见、一致性统计，以及字段级规则/LLM 自动冲突裁决。
- 对 Prompt、模型版本和抽取一致性做更大规模消融实验。
- 为公网演示补充 CI、自动证书与访问限流，收紧账号安全，并继续只发布合成演示库。
- 问答增加可选向量检索与多轮追问；简历匹配加入可选偏好过滤与非 Windows OCR；学习计划增加版本回滚与导出；学习资源增加链接巡检。

## 9. 项目运行方法

### 9.1 环境要求

- Windows 10/11 与 PowerShell。
- Python 3.11（`pyproject.toml` 限定 `>=3.11,<3.12`）。
- Node.js 与 npm；前端使用 Vite 7，建议使用其支持的 Node.js 20.19+ 或 22.12+。
- SQLite 由 Python 标准库提供。
- Chrome/CDP 只在显式运行 BOSS 在线采集时需要；合成演示、离线测试和 API 不需要 Chrome。

### 9.2 后端安装与环境变量

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e .
Copy-Item .env.example .env
```

`.env.example` 只包含空密钥和路径模板。只有需要真实 DeepSeek 功能时才在本地 `.env` 填写 `DEEPSEEK_API_KEY`；不得提交 `.env`。

### 9.3 构建合成演示数据库

仓库不会提交本地 SQLite。使用合成夹具重建可展示演示库：

```powershell
python scripts\build_stage_c_demo.py --database data\stage_c_demo.db
```

完整工作台演示（64 条合成岗位，供简历匹配、问答、质量评估等使用）可运行：

```powershell
python scripts\build_showcase.py --database data\showcase.db
```

也可直接双击 `启动演示.cmd`：以 `JOBINSIGHT_DEMO_MODE=1` 启动本机服务、自动构建或复用 `data/showcase.db`，并剥离本地 `.env` 中的密钥。如果只需要空的正式 Schema 和来源登记，可运行：

```powershell
python scripts\init_db.py
```

### 9.4 启动后端与前端

后端终端：

```powershell
.\.venv\Scripts\Activate.ps1
python -m uvicorn jobinsight.api.app:app --host 127.0.0.1 --port 8000 --reload
```

前端终端：

```powershell
Set-Location frontend
npm ci
npm run dev
```

访问 `http://127.0.0.1:5173/`。前端默认调用 `http://127.0.0.1:8000/api`；需要修改时可设置 `VITE_API_BASE_URL`。

公网演示单进程运行时，先完成前端构建，再通过 `scripts/serve_public.py` 暴露合成演示库：

```powershell
$env:JOBINSIGHT_ALLOWED_HOSTS = "your.domain.example,*.tunnelmole.net"
$env:JOBINSIGHT_HOST = "0.0.0.0"
$env:PORT = "8787"
.\.venv\Scripts\python.exe scripts\serve_public.py
```

脚本强制演示模式并校验只含合成来源；公网监听必须显式允许 Host，建议放在 HTTPS 反向代理或隧道之后。

### 9.5 测试与构建

```powershell
# JobInsight Python 离线测试
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# 内置采集器离线测试（不启动 Chrome、不访问网站）
Set-Location collectors\boss-zhipin-scraper
..\..\.venv\Scripts\python.exe -m unittest discover -s tests -v
Set-Location ..\..

# 前端辅助逻辑测试与生产构建
Set-Location frontend
npm run test:unit
npm run build
Set-Location ..
```

在线采集、真实 DeepSeek 调用和真实数据导入都不是默认安装验证步骤，需要单独确认来源权限、配置和输入范围。依赖本地未入库文件（`data/jobinsight.db`、`data/stage_e2_import_test.db`、`data/processed/`、`reports/` 等）的测试在文件缺失时会自动跳过，不会导致干净克隆的全量测试失败。

## 10. 核心目录说明

```text
JobInsight/
├─ backend/jobinsight/          Python 核心包
│  ├─ api/                      FastAPI 入口、岗位/统计/就业建议接口
│  ├─ career/                   账号档案、评估、学习计划、历史删除、混合搜索
│  ├─ collectors/               适配、预检、Manifest、批次编排、公开首页与本地采集
│  ├─ education/                学历确定性标准化
│  ├─ insight/                  市场洞察、技能关联、简历匹配、RAG 问答、学习资源、质量评估、采集 Agent
│  ├─ llm/                      DeepSeek 客户端、JD 抽取、职业建议
│  ├─ quality/                  JD 清洗、脱敏和质量检测
│  ├─ services/                 数据、抽取、质量、标准化和建议服务
│  ├─ skills/                   技能规则标准化器
│  ├─ db.py                     SQLite Schema 与持久化
│  └─ models.py                 统一岗位与来源策略模型
├─ collectors/boss-zhipin-scraper/
│                               内置 MIT 开源采集器及其测试/许可证
├─ config/                      数据源、执行开关、职业/技能映射、学习资源目录
├─ data/synthetic/              可提交的合成演示输入与预期抽取
├─ experiments/                 传统规则与 DeepSeek 对比实验源码
├─ frontend/                    Vue 3 页面、API 客户端、系统样式和前端测试
├─ scripts/                     初始化、清洗、抽取、标准化、演示启动和验证入口
├─ tests/                       JobInsight Python 自动化测试
├─ .env.example                 无凭据环境变量模板
├─ pyproject.toml               Python 包与依赖配置
├─ README.md                    快速开始和操作入口
├─ THIRD_PARTY_NOTICES.md       第三方组件版权说明
└─ PROJECT_OVERVIEW.md          本交接文档
```

本地的 `reports/`、`results/`、真实 `data/raw/`、`data/processed/`、SQLite 和备份不会上传 GitHub。`data/synthetic/` 与 `tests/fixtures/` 是明确标记的合成数据，供离线复现使用。

## 11. 报告与 PPT 制作参考

本节只提供素材和讲解思路，不生成 PPT 文件。

### 11.1 推荐汇报结构

1. 项目背景与研究意义：招聘文本非结构化、表达不统一，为什么需要规则与 LLM 协同。
2. 系统需求与总体设计：数据追溯、原始证据保护、结构化抽取、可视化和就业建议。
3. 技术架构：Vue—FastAPI—SQLite，以及采集、清洗、抽取、标准化分层。
4. 数据处理与算法：`job_id` 关联、幂等导入、F1 清洗、F2 抽取、F3 标准化。
5. 对比实验：24 条、8 类、人工 Ground Truth、同样本评价设计。
6. 实验结果：学历/经验分类指标、专业/软技能集合指标、耗时和 Token。
7. 扩展系统：个人档案与技能评估、简历匹配、技能关联、RAG 岗位问答、学习建议与资源目录、学习计划、数据质量评估和 LLM 采集 Agent。
8. 结论：不同字段适合不同方法，混合架构优于“一种方法包办全部”。
9. 局限与下一步：样本量、技能词典、经验 Schema、人工复核、OCR/平台限制和授权边界。

### 11.2 建议展示的素材

- 系统页面：数据概览、岗位库、岗位详情、技能关联、岗位问答、简历匹配、就业建议、学习计划、数据质量各一张。
- 架构图：本文“整体技术架构” Mermaid 图。
- 业务流程图：本文“核心业务流程” Mermaid 图。
- 数据保护图：原始 JD → 清洗 JD → 抽取 → 标准化四层分离。
- 实验图：学历/经验 Accuracy、专业/软技能 Precision/Recall/F1、处理时间对比。
- 典型案例：规则漏提、LLM 漏提、两者均正确、两者均有误各一例。

讲解时要明确：DeepSeek 不是人工标准答案；本次对比复用历史模型结果；24 条样本只支持小规模课程实验结论；真实数据和人工标注没有上传公开仓库。

