# JobInsight

在同一套系统里查看岗位数据、核对技能来源、用简历匹配岗位，再把技能差距转成可跟踪的练习。

## 在 Windows 上运行

- **已有开发环境**　双击 `启动系统.cmd` 读取本机配置的岗位库，或双击 `启动演示.cmd` 使用独立的 64 个合成岗位。启动后浏览器会打开本地地址，按 Ctrl+C 关闭服务。在终端设置环境变量 `JOBINSIGHT_NO_BROWSER=1` 可只打印地址。
- **离线演示压缩包**　完整解压到可写目录后运行 `启动演示.cmd`。包内已包含 Python 运行环境和前端。可以上传同目录的 `示例简历.txt`。无需密钥即可使用本地分析、学习计划、岗位问答和采集实验室。访问外部课程和选用第三方模型需要网络。
- **全新源码目录**　安装 64 位 Python 3.11 和 Node.js 22.12 或更高的兼容版本，在项目根目录运行以下命令。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
.\启动演示.cmd
```

修改前端后请重新运行 `npm.cmd --prefix frontend run build`。演示模式跳过项目 `.env`，首次运行用本机回环接口和 CSV 建立 `data/showcase.db`，后续只复用经过来源校验的演示库。常规模式使用 `JOBINSIGHT_API_DB_PATH` 指向已有岗位库。不要把个人数据库、原始招聘数据或密钥放进分享包。

## 体验系统

1. 从“简历匹配”导入 PDF、DOCX、TXT、Markdown 或图片，也可以粘贴文本。文件上限为 8 MB，文字上限为 8 万字符。PDF 最多 8 页，其中最多 4 页需要扫描识别。图片与扫描页使用本机 Windows OCR，识别不可用时可改为粘贴文字。文件和全文在服务端内存中处理，不写入数据库，不交给大模型。
2. 核对技能和条件，选择岗位或粘贴自己的招聘要求。专业技能按 2 分、通用能力按 1 分计算加权覆盖率，学历与经验单独对照。覆盖率只衡量材料中体现的技能。可勾选希望先学的项目，模拟补齐后的变化。
   在“核对信息”步骤选择“批量对比岗位表”，可下载 CSV 模板或导入 JSON 数组。每批最多 100 条、512 KB。至少提供“岗位名称”和“岗位要求”。批量识别会跳过未找到明确要求或重复的记录，选择具体岗位后可以调整技能和加分项。岗位表不会写入公共岗位库。
3. “就业建议”支持本地练习、可选 AI 建议和可搜索的资料库。课程和文档取自 `config/learning_resources.json`。标记为“搜索”的链接会将关键词带到 B 站。课程可能需要登录或选课。未填写个人密钥时，本机访问可使用服务端密钥；远程访问生成 AI 建议需要先登录，以免匿名消耗服务端额度。
4. “岗位问答”用本地 BM25 与 TF-IDF 检索，展示统计范围和引文。可按需启用模型提取原文。“采集实验室”的规则模式用本机合成接口比较策略，Agent 模式可由 DeepSeek 调度公开首页、本地导出或合成接口。“数据质量”展示数据来源、人工复核及可用的本地评测。
5. 登录后可保存评估、创建计划并跟踪进度。自定义岗位仅支持本地计划。清除本次简历不会删除已保存的记录，可在“技能评估”或“学习计划”中查看关联记录后单独删除。

### 用模型调度采集

在常规模式下前往 `/lab?mode=agent`。服务端读取本机 `DEEPSEEK_API_KEY`。每次启动前需选择目标、预算并勾选费用确认。每轮仅发送任务类型、可选工具及匿名编号、覆盖统计和前轮结果。每轮调用一次，最多四轮，失败时不自动重试模型。模型只能在可用动作中选择，无法指定 URL、文件路径或数据库写入操作。

- **BOSS 公开首页** 先核对 robots，读取公开首页并选择最多三个无查询参数的公开详情链接。重定向、限流、验证或不符合预期的响应会停止任务。首页未标出的薪资留空，分类来自本地标题规则。列表数据和运行记录存放在本机 `data/raw/boss_public/<批次编号>/`，不会自动进入主库或随源码提交。
- **BOSS 本地导出** 用旧版采集器的 Manifest 和 JSON 逐批预检，模型根据已有详情数与新的观测调整下一批。结果仅在临时库中核对，不重复写入历史批次。
- **合成岗位** 使用本机分页和详情接口，可模拟 503、429，适合复现实验。离线演示模式禁用公开首页和真实批次，也不会加载项目密钥。无密钥时仍可使用规则策略对比。

公开批次可通过下列命令进行预检。将批次编号替换为页面显示的 32 位编号，数据库路径替换为当前服务使用的真实库。确认预检结果后才执行第二行。导入复用原有 BOSS JSON 适配器，检查编号、链接与内容去重键，先在临时库演练，自动备份目标库并更新学历统计。数据来源的许可状态不会因此改变，原始数据仅留在本机。

```powershell
.\.venv\Scripts\python.exe scripts\import_boss_public.py <批次编号> --database data\stage_e2_import_test.db
.\.venv\Scripts\python.exe scripts\import_boss_public.py <批次编号> --database data\stage_e2_import_test.db --apply
```

### 补采已有 BOSS 岗位详情

在原采集器的专用 Chrome 中手动登录 BOSS，保持本机 9222 端口的专用窗口打开。以下命令从当前库挑选缺少正文的岗位，按职业轮换。请为每一批使用独立目录，续跑时跳过创建队列的第一条 Python 命令。

```powershell
$batch = 'data/raw/boss_login/local-01'
$db = 'data/stage_e2_import_test.db'
.\.venv\Scripts\python.exe scripts\collect_boss_details.py $batch --database $db --prepare-only
.\.venv\Scripts\python.exe scripts\collect_boss_details.py $batch --database $db --limit 12
.\.venv\Scripts\python.exe scripts\import_boss_details.py $batch --database $db
.\.venv\Scripts\python.exe scripts\import_boss_details.py $batch --database $db --apply
```

采集器检查 robots 和详情直达链接，遇登录失效、验证、限流或异常跳转会停止。预检核对岗位编号和 URL，正式导入前备份数据库，只补充空白正文及缺失薪资。原有完整记录保持不变。

技能抽取单独执行。默认仅处理已成功抽取的本批结果。明确同意向 DeepSeek 发送本批清洗脱敏后的岗位正文、承担调用费用后，才在命令末尾增加 `--paid-batch-limit N`。N 为当前目录累计的模型调用上限，范围 0 至 50。脚本关闭自动重试，使用本地标记避免重复计费。

```powershell
.\.venv\Scripts\python.exe scripts\extract_boss_details.py $batch --database $db
```

### 开发验证

运行过演示模式后，从项目根目录执行下列命令即可用合成数据验证主要功能。

```powershell
$env:PYTHONPATH = "$PWD\backend;$PWD"
$env:JOBINSIGHT_API_DB_PATH = "data/showcase.db"
$env:JOBINSIGHT_DEMO_MODE = "1"
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_resume_matching.py" -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_insight_studio.py" -v
npm.cmd --prefix frontend run test:unit
```

缺少本地研究数据（真实岗位库、`data/processed/`、`reports/` 冻结产物等）的测试会自动跳过，不会阻断干净仓库的全量测试。关闭测试终端可恢复原来的环境变量。构建独立 Windows x64 演示包时，在已完成前端构建的源码目录运行 `.\.venv\Scripts\python.exe scripts\build_portable.py dist\JobInsight-Windows-x64.zip`。请选择新文件名，脚本会拒绝覆盖已有压缩包。

## 公网演示部署

默认公网入口只使用合成演示库并强制演示模式：不读取 `.env`、移除服务端模型密钥、禁用真实来源采集 Agent，启动前用 `verify_demo` 校验数据库只含 `studio_synthetic`。

```powershell
npm.cmd --prefix frontend run build
$env:JOBINSIGHT_ALLOWED_HOSTS = "your.domain.example,*.tunnelmole.net"
$env:JOBINSIGHT_HOST = "0.0.0.0"
$env:PORT = "8787"
.\.venv\Scripts\python.exe scripts\serve_public.py
```

- 默认使用并自动构建 `data/public-showcase.db`；如通过 `JOBINSIGHT_PUBLIC_DB` 或 `--database` 指定其他路径，也只接受纯合成演示库，混有真实来源会拒绝启动。
- 公网监听必须显式设置允许的 Host；只监听本机时默认仅允许 `127.0.0.1`/`localhost`，隧道域名仍需加入允许列表。`--forwarded-allow-ips` 默认为 `127.0.0.1`，仅在反向代理或隧道来自本机时信任 `X-Forwarded-*`。
- 放在 Nginx/Caddy 后请终止 HTTPS 并转发到本机端口；也可用隧道临时公开，例如 `cloudflared tunnel --url http://127.0.0.1:8787` 或 `npx tunnelmole 8787`，再把分配的域名加入 `JOBINSIGHT_ALLOWED_HOSTS`（免费隧道可能有速率限制或提示页，长期部署建议使用有账号的固定隧道或容器/云主机）。
- 公开演示库旁会生成 `data/public-showcase.db.career.db` 保存访问者账号、会话、评估和计划。重置演示时停止服务并删除这两个数据库文件后重新启动即可。
- 前端独立部署时可用 `JOBINSIGHT_CORS_ORIGINS` 以逗号分隔追加允许的跨域来源；同源单进程部署无需配置。

### 仅限课堂的真实数据演示

本机可用 `scripts/build_classroom.py` 将两个来源投影至全新的 `classroom.db`。BOSS 直聘仅展示结构化字段、技能摘要与原站链接。2025 年北京招聘文本来自[北京市公共数据开放平台](https://data.beijing.gov.cn/zyml/ajg/srlsbj/466e22a6b0314b4298864dcfb1a50803.htm)，本地词典按原文提取技能。课堂库不复制原始采集文件、账号库或采集日志。BOSS 的授权状态仍为待确认，仅限课程交流，勿公开分发。

```powershell
.\.venv\Scripts\python.exe scripts\build_classroom.py data\stage_e2_import_test.db data\classroom.db
$env:JOBINSIGHT_CLASS_CODE = [Guid]::NewGuid().ToString("N").Substring(0,16)
Write-Host "课堂访问码 $env:JOBINSIGHT_CLASS_CODE"
.\.venv\Scripts\python.exe scripts\serve_public.py --classroom --database data/classroom.db --host 127.0.0.1 --port 8787 --allowed-hosts 127.0.0.1,localhost
```

将 HTTPS 反向代理的上游 Host 设为 `127.0.0.1:8787`，或把分配的域名加到允许列表。访问码通过 HTTPS 表单提交，浏览器只保留会话 Cookie。不要提交数据库、访问码或隧道日志。课堂演示只用示例简历和测试账号，课堂模式禁用真实采集和个人模型密钥。结束时先关闭隧道，再停止演示服务。

### GitHub Pages 浏览器版

[课堂入口](https://wwwchangjin.github.io/jobinsight/) 由独立的 `gh-pages` 分支发布。在独立 Web Worker 中用 Pyodide 运行 FastAPI 和 SQLite，岗位查询、技能分析、问答、简历匹配与本地计划均在当前设备完成。首次访问加载约 20 MB。仅支持文字版 PDF、DOCX、TXT 和 MD。测试账号与计划在当前标签页的会话存储中保留，关闭标签页后可能丢失。默认使用本地分析，浏览器版不支持系统 OCR。选择 AI 时，在右上角「AI 设置」中输入个人 DeepSeek 密钥。密钥只保留在页面内存，刷新、清除或退出后需重新输入。Worker 转发模型请求，不将密钥写入数据库。外部模型只接收当前功能需要的输入，包括问题与统计、技能清单、计划和调整意见或匿名采集状态。不要填写个人资料。采集实验室支持课堂样本分批核验、合成回放和[纽约市政府招聘开放数据](https://data.cityofnewyork.us/d/kpav-sd4t)实时采集，采集结果不合并进主库。

Cloudflare 部署使用 `deploy/worker/wrangler.jsonc` 和 `deploy/relay/wrangler.jsonc`。在对应目录分别运行 `wrangler deploy` 和 `wrangler pages deploy site --branch main`。Pages Functions 使用服务绑定将请求传给同一个 Worker。Worker 固定请求 DeepSeek Flash，仅允许指定的任务、响应格式和输出长度。SQLite Durable Object 只记录散列标识、次数及过期时间。每密钥每分钟 6 次、每天 60 次，每 IP 每分钟 18 次、每天 180 次，全站每天 500 次、每月 5000 次。按北京时间自然分钟、日、月重置。请求在转发前计数，失败也占用额度。Agent 单次任务最多 4 轮。次数限制不等同于金额限制。可用 Node 24 运行 `node --test deploy/worker/limits.test.mjs` 验证。

发布前使用上面的流程生成独立课堂库。将随机访问码单独保存到仓库外的 UTF-8 文件。浏览器端通过 PBKDF2 和 AES-GCM 解密快照。静态站点无法限制离线尝试或撤回已下载的旧版本，只应使用可供课堂共享的脱敏样本，禁止加入个人资料。依赖 Python 3.11、Node、Git 和 Python 的 `cryptography` 包。以下示例使用仓库外的专用工作目录，首次构建需要联网。

```powershell
$work = Join-Path $env:TEMP "jobinsight-build"
$site = Join-Path $work "pages"
python deploy/browser/prepare.py $work
git clone -b gh-pages --single-branch https://github.com/wwwchangjin/jobinsight.git $site
$env:VITE_BROWSER_CLASSROOM = "1"
npm.cmd --prefix frontend run build -- --base=/jobinsight/ --outDir $site
Remove-Item Env:VITE_BROWSER_CLASSROOM
python scripts/build_pages.py "$work/runtime" $site data/classroom.db "$HOME/class-code.txt"
git -C $site status --short
```

重建已有分支时沿用原访问码。发布前检查所列文件，勿将源数据库、访问码或工作目录直接提交到 Pages。项目本机运行和容器部署仍使用原有的 HTTP 服务。

### 长期稳定部署（Docker + 域名）

仓库提供多阶段 `Dockerfile`、`docker-compose.yml` 以及 `deploy/Caddyfile.example`、`deploy/nginx.conf.example`。镜像只包含 Python 运行时、后端代码、配置、合成数据源和前端构建产物，不包含 `.env`、本地数据库、采集器或测试；容器启动仍强制演示模式。

在已安装 Docker 与 Compose 插件的服务器上，从仓库目录执行：

```bash
export JOBINSIGHT_ALLOWED_HOSTS="demo.example.com"
docker compose up -d --build
```

- compose 只把容器 8787 端口发布到服务器回环地址 `127.0.0.1:8787`，需由 Caddy/Nginx 提供公网 HTTPS。复制 `deploy/Caddyfile.example` 或 `deploy/nginx.conf.example`，替换域名与证书路径，把域名 A 记录指向服务器并放行 80/443。Caddy 会自动申请证书；Nginx 示例需配合 certbot 等签发 `/etc/letsencrypt/live/` 证书。
- 国内服务器构建慢时可先执行 `export PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple`（或改用其他可信 PyPI 镜像）再构建；`docker build` 同样支持 `--build-arg PIP_INDEX_URL=...`。
- 持久化：`jobinsight-data` 卷挂载到容器 `/data`，保存 `public-showcase.db` 和访问者个人数据 `public-showcase.db.career.db`；重启、重建镜像不会丢失。`docker compose down` 不删卷，只有 `down -v` 会删除。
- 备份示例：`docker run --rm -v jobinsight-data:/data -v "$PWD/backup:/backup" alpine tar czf /backup/jobinsight-$(date +%F).tar.gz -C /data .`；恢复前先停止服务。
- 更新：拉取代码后执行 `docker compose up -d --build`。
- 云容器平台：直接使用仓库的 `Dockerfile`，将平台分配的域名填入 `JOBINSIGHT_ALLOWED_HOSTS`；平台若要求固定监听端口，设置 `PORT`（如 Hugging Face Spaces 为 `7860`）。只有把平台持久卷挂载到 `/data` 才能长期保留访问者账号；无持久卷的免费实例重启后会重置为合成演示数据。
- 公网部署仍只允许纯合成演示库；不要在公开服务挂载真实来源数据库或配置服务端模型密钥。

## 个人档案和学习计划

沿用 FastAPI、SQLite 和 Vue。启动步骤见下方。首次启动会在 API 岗位库旁建立独立的 `<库名>.career.db`，例如 `data/stage_c_demo.career.db`。该文件包含个人数据、会话摘要、评估、计划和向量。切换岗位库时会切换个人数据文件。备份时分别保管，勿提交或公开。

1. 在“岗位库”搜索，或从概览中的职业分类进入。搜索条件和页码保存在地址栏。关键词搜索无需模型。
2. 注册并填写个人档案。技能评估使用已保存的技能，真实岗位只使用能追溯到成功抽取及清洗文本的已接受 F3 技能。合成演示库使用示例抽取。没有可用技能的岗位仍可浏览。
3. 从岗位详情或“技能评估”选择岗位，查看已匹配与未匹配项。历史记录保留评估时的输入，与原有按职业汇总的“就业建议”分开。
4. 从评估结果打开“学习计划”，可直接生成本地计划。使用 DeepSeek 时需在当前标签页保存个人密钥。AI 生成及修订会产生模型请求和可能的费用。仅对允许展示且允许模型处理的来源启用。请求包括岗位标题、技能比对、最新保存的档案偏好和最多 30 条经历（每条说明最多 1200 字）。修订还会发送当前计划、近期 8 条修订和本次意见。不要在档案及反馈里填写敏感信息。
5. 标记任务进度或选中一处独有文本进行局部修订。整体重新生成将替换任务并重置进度。失败的修订不写入历史。

登录令牌及个人模型密钥使用浏览器 sessionStorage，同源脚本可访问。后端只保存令牌摘要，令牌有效期 24 小时。规划专用密钥随请求传递，不写入后端数据库。原有抽取使用服务端配置。就业建议可使用服务端密钥或按次输入个人密钥；远程请求未携带个人密钥时需要已登录账号，避免匿名消耗服务端额度。默认用于本机开发，远程使用需配置 HTTPS、访问限制和匹配的 CORS 来源。

### 可选的千问向量功能

在本地 `.env` 配置 `JOBINSIGHT_QWEN_KEY` 后重启 API。更新档案向量和构建索引会向千问提交文本并可能计费。岗位索引只包含获准展示和进行模型处理的岗位的标题、领域、城市、行业及技能。使用当前 API 指向的数据库路径，先启动一次 API 完成初始化，再运行以下示例。

```powershell
python scripts/index_career_jobs.py --database data/stage_c_demo.db --allow-paid-requests
```

在岗位库勾选混合搜索并输入关键词。查询向量与本地索引计算余弦相似度，再按倒数排名融合关键词结果。库变更后可重新构建索引，过期条目会被跳过。未配置、无索引或服务异常时自动回退到关键词搜索。档案向量需在个人档案页手动更新，不会自动用于岗位排序。

## 环境

- Windows / PowerShell
- Python 3.11（当前 `.venv` 为 3.11.9）
- `python-dotenv`（仅用于本地 `.env` 凭据加载）
- SQLite（Python `sqlite3`）

## 分别运行后端与前端

以下初始化命令用于新环境。已有环境可直接启动。若 Windows 上 Python 3.11 无法从含中文的路径加载可编辑安装，在项目根目录运行 `$env:PYTHONPATH = "$PWD\backend"`。完整回归测试依赖本机的采集、清洗和实验文件，只有演示数据时可单独执行 `python -m unittest discover -s tests -p test_career_workspace.py -v`。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
if (!(Test-Path .env)) { Copy-Item .env.example .env }
python scripts\build_stage_c_demo.py --database data\stage_c_demo.db
python -m unittest discover -s tests -v
```

启动 FastAPI 与 Vue：

```powershell
# 终端 1
python -m uvicorn jobinsight.api.app:app --app-dir backend --host 127.0.0.1 --port 8000 --reload

# 终端 2
Set-Location frontend
npm ci
npm run dev
```

联调时打开后端地址下的 `/api/health` 确认服务，接口文档在 `/docs`。开发代理启动时先检查本机 8000，再检查 8765。要指定其他端口，请在运行 `npm run dev` 前设置 `$env:JOBINSIGHT_API_PORT='端口号'`。启动脚本会打印实际地址，直接打开该地址无需另启前端。Swagger 中先用 `/api/auth/login` 登录，再将返回的 `accessToken` 填入 Authorize。上传简历或岗位表时选择与文件扩展名相符的 `kind`，请求体使用文件原始字节。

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
if (!(Test-Path .env)) { Copy-Item .env.example .env }  # 仅在 .env 不存在时执行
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

