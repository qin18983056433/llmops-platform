# LLMOps 原生 AI 应用开发平台

面向大语言模型应用的开发与管理平台，提供智能体应用、知识库检索、可视化工作流、工具调用及应用发布能力。前后端独立运行，耗时的文档处理等任务由 Celery 执行。

## 功能概览

- **智能体应用**：配置提示词与模型，调试对话，管理会话、应用配置及发布版本。
- **知识库与检索**：上传文档、解析与分段、向量检索和数据集管理。
- **可视化工作流**：支持开始、结束、大模型、代码、知识库检索、HTTP 请求、工具和模板转换等节点。
- **工作流模板**：导出当前草稿为版本化 JSON，导入前校验预览，清理凭据与工作区依赖后创建新草稿；提供无需模型的演示模板。
- **模型与工具**：集成多种模型提供商、内置工具及自定义 API 工具。
- **账号与发布**：支持邮箱密码登录、GitHub OAuth、API Key、Web 应用及微信公众号相关接口。
- **辅助能力**：会话摘要与建议问题、语音相关接口及应用分析。

具体可用能力取决于模型、存储及第三方服务配置。

工作流模板操作与 Dify 功能取舍说明见 [功能适配评估](docs/dify-feature-review.md)，可通过工作区 → 工作流的「从模板导入工作流」导入 [演示模板](examples/workflows/greeting.llmops.json)。

## 技术架构

```text
浏览器
  ├─ Vue 前端（本地 Vite / 部署时 Nginx 静态服务）
  └─ Flask API
       ├─ PostgreSQL：账号、应用、知识库及会话等业务数据
       ├─ Redis：缓存和 Celery 消息队列
       ├─ Weaviate：向量存储与检索
       ├─ Celery worker：文档构建等异步任务
       └─ 模型 API、腾讯云 COS、OAuth 及其他外部服务
```

| 层级 | 主要技术 |
| --- | --- |
| 前端 | Vue 3、TypeScript、Vite、Pinia、Vue Router、Arco Design、Tailwind CSS、Vue Flow、ECharts |
| 后端 | Python、Flask、SQLAlchemy、Flask-Migrate、Injector、JWT |
| AI 与任务 | LangChain、LangGraph、Celery、Unstructured |
| 数据与部署 | PostgreSQL 15、Redis 6、Weaviate 1.28.4、Docker Compose、Nginx |

容器构建使用 Python 3.11 和 Node.js 24。本项目也已在 Windows 的 Python 3.11、Node.js 24 环境完成本地启动验证；这不代表全部业务功能均已验证。

## 项目目录

```text
.
├─ api/
│  ├─ app/http/              # Flask 应用入口与依赖注入
│  ├─ config/                # 配置读取与默认值
│  ├─ internal/
│  │  ├─ core/               # 智能体、模型、工具、检索与工作流
│  │  ├─ handler/            # HTTP 请求处理
│  │  ├─ service/            # 业务服务
│  │  ├─ model/              # 数据模型
│  │  ├─ schema/             # 请求校验与序列化
│  │  ├─ router/             # 路由注册
│  │  ├─ migration/          # 数据库迁移
│  │  └─ task/               # Celery 任务
│  ├─ pkg/                   # OAuth、分页、响应等公共组件
│  ├─ storage/               # 存储资源与运行日志
│  ├─ test/                  # 后端测试
│  ├─ .env.example           # 后端环境变量示例
│  ├─ requirements.txt       # 后端锁定依赖
│  └─ requirements-windows.txt
├─ ui/
│  ├─ src/                   # 页面、组件、路由、状态与 API 调用
│  ├─ public/                # 静态资源
│  └─ Dockerfile             # 前端构建与静态部署
├─ docker/
│  ├─ docker-compose.yaml    # 完整服务编排
│  ├─ nginx/                 # 反向代理与 TLS 配置
│  └─ postgres/init.sql      # PostgreSQL 初始化扩展
├─ scripts/                  # Windows 开发启动与停止脚本
└─ docs/local-development.md # Windows 开发补充说明
```

## 运行方式与端口

可以选择完整 Docker 部署，也可以在本机运行前后端，连接其他机器提供的基础服务。本地开发不要求安装 Docker。

| 服务 | 本地开发 / Compose 默认端口 | 说明 |
| --- | --- | --- |
| 前端 | 5172 / 3000 | Compose 中前端通过 `/api` 调用反向代理 |
| API | 5001 | 本地直接访问 API，不加 `/api` 前缀 |
| Nginx 网关 | 80、443 | 当前仓库配置将 HTTP 重定向到 HTTPS |
| PostgreSQL | 5432 | 业务数据库 |
| Redis | 6379 | 缓存、任务队列和任务结果 |
| Weaviate | 8080、50051 | HTTP 与 gRPC 两个端口均需可连接 |

## Windows 本地开发

以下命令均从项目根目录执行。当前开发环境使用虚拟机 `192.168.10.19` 提供 PostgreSQL、Redis 和 Weaviate；如环境不同，请替换地址和凭据。

### 1. 安装依赖

准备 Python 3.11、Node.js 24 和 npm，然后在 PowerShell 中运行：

```powershell
python -m venv api/venv
.\api\venv\Scripts\python.exe -m pip install -r api/requirements-windows.txt

cd ui
npm.cmd ci
cd ..
```

Windows 依赖文件包含文件类型识别所需的 libmagic DLL。使用 `npm.cmd` 可以避开 PowerShell 对 `npm.ps1` 的执行策略限制。Docker 与本地统一使用 npm 和仓库中的 `package-lock.json`。

### 2. 配置后端

首次配置时复制示例；如果 `api/.env` 已存在，请直接编辑，不要覆盖已有配置：

```powershell
Copy-Item api/.env.example api/.env
```

在 `api/.env` 中配置以下关键变量。尖括号内容需替换为实际值：

```dotenv
FLASK_DEBUG=1
FLASK_ENV=development
SERVICE_IP=127.0.0.1
SERVICE_API_PREFIX=http://127.0.0.1:5001
JWT_SECRET_KEY=<本地开发签名密钥>
WTF_CSRF_ENABLED=False

SQLALCHEMY_DATABASE_URI=postgresql://postgres:<数据库密码>@192.168.10.19:5432/llmops?client_encoding=utf8
SQLALCHEMY_ECHO=False

REDIS_HOST=192.168.10.19
REDIS_PORT=6379
REDIS_PASSWORD=<Redis密码>
REDIS_DB=10
CELERY_BROKER_DB=11
CELERY_RESULT_BACKEND_DB=12

WEAVIATE_HTTP_HOST=192.168.10.19
WEAVIATE_HTTP_PORT=8080
WEAVIATE_GRPC_HOST=192.168.10.19
WEAVIATE_GRPC_PORT=50051
WEAVIATE_API_KEY=<Weaviate密钥>

OPENAI_API_KEY=<有效的模型服务密钥>
OPENAI_API_BASE=<服务商提供的OpenAI兼容API地址>
LANGCHAIN_TRACING_V2=false
```

数据库密码中包含特殊字符时，应先进行 URL 编码。`WEAVIATE_API_KEY` 需要自行添加到环境文件中，示例文件未列出该项。

本地缓存和 Celery 使用 Redis DB `10`、`11`、`12`，与 Compose 默认的 `0`、`1` 分开；API 和本地 worker 必须使用相同的队列配置。**这只隔离 Redis，连接虚拟机现有 PostgreSQL 和 Weaviate 时，开发操作仍会修改共享业务数据。**如需完整隔离，应使用独立开发数据库和向量服务。

### 3. 配置前端

创建 `ui/.env.development.local`：

```dotenv
VITE_API_PREFIX=http://127.0.0.1:5001
```

该文件会覆盖 `ui/.env.development` 中的旧服务地址。`api/.env` 和前端 `*.local` 文件均由 Git 忽略。

### 4. 启动服务

分别在三个 PowerShell 终端中运行：

```powershell
# 终端 1：Flask API，支持代码重载
powershell -ExecutionPolicy Bypass -File .\scripts\dev.ps1 api

# 终端 2：Vite 前端，支持热更新
powershell -ExecutionPolicy Bypass -File .\scripts\dev.ps1 ui

# 终端 3：异步任务，文档处理等功能需要
powershell -ExecutionPolicy Bypass -File .\scripts\dev.ps1 worker
```

访问 <http://localhost:5172>。后端地址为 <http://127.0.0.1:5001>。前端脚本固定监听 5172，端口占用时会报错，不会自动切换端口。

各终端按 `Ctrl+C` 停止。Windows worker 使用 `solo` 模式，修改任务代码后需要手动重启。启动脚本不会自动执行数据库迁移。

`scripts/stop-dev.ps1` 仅停止 `api/tmp/dev/*.pid` 中记录且匹配启动脚本的后台进程；`dev.ps1` 本身不创建这些 PID 文件，因此它不是所有开发进程的通用停止命令。

只开发前端时，可将 `VITE_API_PREFIX` 改为 `http://192.168.10.19:5001`，仅启动 UI。此模式下使用的是虚拟机后端代码及其 OAuth 配置。

## 模型目录与辅助智能体

模型目录核对日期：**2026-11-30**。当前启用的五个提供商通过各自的 `catalog.yaml` 加载官方文本/对话模型，条目包含官方来源、核对日期、能力及已核实的限制：

| 提供商 | 目录条目 | 来源 |
| --- | --- | --- |
| OpenAI | 37，含官方仍可用的别名与快照 | [官方模型目录](https://developers.openai.com/api/docs/models/all) |
| Moonshot / Kimi | 6，K2 系列标注仅限老账号 | [官方模型列表](https://platform.kimi.com/docs/models) |
| DeepSeek | 2，Flash 和 V4 Pro | [官方模型与价格](https://api-docs.deepseek.com/quick_start/pricing/) |
| 通义千问 | 20，来自官方文本生成指南 | [官方文本与视觉模型指南](https://help.aliyun.com/zh/model-studio/text-generation-model) |
| Ollama | 258 个官方模型库条目 | [官方模型库](https://ollama.com/library) |

这里的范围是项目现有对话接口可接入的文本/图文模型，不包含图像生成、音频、向量、深度研究专用接口或受限的安全研究模型。Ollama 按模型库默认条目收录，不枚举每种量化、大小和平台标签，也不表示本机已安装这些模型；调用前需自行 `ollama pull <模型名>`。文心目录在当前 `providers.yaml` 中未启用，本次未新增其接入。

官方有模型不代表当前账号或中转服务开放了调用权限。Kimi K2 系列存在账号及下线时间限制；旧的 Moonshot v1 等配置文件保留供已有应用读取，但不再显示在新选择列表。未能从官方文档核实的上下文/输出限制使用 `0` 表示未知，价格通过 `pricing_verified` 标识；未知价格的本地估算不能作为实际账单。美元定价保留 `USD`，不会擅自换算成人民币。

辅助智能体默认使用 **GPT-6.1 Terra**：

```dotenv
ASSISTANT_AGENT_MODEL=gpt-6.1-terra
```

`ASSISTANT_AGENT_ID` 仍表示业务数据库中的应用 ID，不能改成模型名。模型切换通过 `ASSISTANT_AGENT_MODEL` 完成。Terra 的工具调用使用 Responses API，配置的 `OPENAI_API_BASE` 必须支持 `/responses`；仅支持 `/chat/completions` 的中转不满足要求。旧版 LangChain 通过本项目适配层处理流式消息、工具调用和工具结果回传，无需升级整个 LangChain 依赖。

API 与 worker 重启后加载新目录；前端刷新后获取模型列表。修改 Compose 配置或代码后需重新构建并更新相应容器，不能只重启旧镜像。

后续可在项目根目录重新抓取官方目录（无需模型 API Key）：

```powershell
.\api\venv\Scripts\python.exe scripts/refresh-model-catalog.py
# 也可只更新一个提供商
.\api\venv\Scripts\python.exe scripts/refresh-model-catalog.py --provider openai
# 离线回归检查，不依赖 Flask 测试夹具或外部服务
.\api\venv\Scripts\python.exe -m unittest discover -s api/tests_unit -v
```

脚本依赖现有后端依赖中的 `requests`、`beautifulsoup4` 和 `PyYAML`。官方页面结构或 API 规则变化时需审核脚本；目录刷新后应运行回归检查，不能仅依据目录条目数量认定全部模型可调用。DeepSeek 的当前规格/价格是本次核实快照，脚本检查型号名称但不会自动推断将来的计费调整。

## 第三方服务配置

| 能力 | 主要变量 | 说明 |
| --- | --- | --- |
| 模型与嵌入 | `OPENAI_API_KEY`、`OPENAI_API_BASE` | 辅助文本任务通过 `UTILITY_MODEL` 配置，默认 `gpt-6-luna`；嵌入服务仍使用 `text-embedding-3-small`，避免改变已有向量维度 |
| 其他模型 | `DEEPSEEK_API_KEY`、`DEEPSEEK_API_BASE`、`MOONSHOT_API_KEY`、`DASHSCOPE_API_KEY`、`qianfan_ak`、`qianfan_sk` | 按实际使用的提供商填写 |
| 腾讯云 COS | `COS_SECRET_ID`、`COS_SECRET_KEY`、`COS_REGION`、`COS_BUCKET`、`COS_SCHEME`、`COS_DOMAIN` | 文件与图片存储相关功能需要 |
| GitHub 登录 | `GITHUB_CLIENT_ID`、`GITHUB_CLIENT_SECRET`、`GITHUB_REDIRECT_URI` | 必须对应 GitHub 中实际创建的 OAuth App |
| 工具 | `GAODE_API_KEY`、`SERPER_API_KEY` | 高德及 Serper 搜索工具需要 |
| 追踪 | `LANGCHAIN_TRACING_V2`、`LANGCHAIN_API_KEY`、`LANGCHAIN_PROJECT` | 未配置追踪服务时可将开关设为 `false` |
| 辅助智能体 | `ASSISTANT_AGENT_ID` | 应指向当前数据库中有效的辅助应用，示例 ID 不保证在新数据库中存在 |
| 辅助智能体模型 | `ASSISTANT_AGENT_MODEL` | 默认 `gpt-6.1-terra`，通过 OpenAI 提供商及 Responses API 调用 |

本地 GitHub OAuth 示例：

```dotenv
GITHUB_CLIENT_ID=<本地开发OAuth应用ID>
GITHUB_CLIENT_SECRET=<对应的Client Secret>
GITHUB_REDIRECT_URI=http://localhost:5172/auth/authorize/github
```

在 GitHub OAuth App 设置中登记相同的回调地址，并统一使用 `localhost` 访问本地前端。新用户首次通过 GitHub 登录时，后端会根据授权信息关联或创建账号；项目未提供可直接使用的通用默认管理员密码。

修改后端环境文件后重启 API 和 worker；修改前端环境文件后重启 Vite。

## Docker Compose 部署

### 1. 部署前配置

准备可运行 Docker Compose 的主机，并检查：

1. 修改 `docker/docker-compose.yaml` 中 API 和 Celery 的环境变量，替换示例凭据、模型地址、服务域名和 OAuth 配置。两个服务的数据库、队列及模型配置应保持一致。
2. 容器内使用服务名连接基础服务，例如 `llmops-db`、`llmops-redis`、`llmops-weaviate`；本地 `.env` 则使用本机或虚拟机地址。Compose 不会自动采用 `api/.env` 代替 YAML 中的配置。
3. 修改 `docker/nginx/conf.d/default.conf` 的域名与证书路径，将相应 TLS 证书和私钥放入 `docker/nginx/ssl/`。当前配置默认将 80 端口重定向到 HTTPS；没有配置证书时不能直接套用。
4. 确认 `SERVICE_API_PREFIX` 指向实际外部 API 地址，例如 `https://<你的域名>/api`，OAuth 回调指向实际前端地址。

前端镜像在构建时将 `VITE_API_PREFIX` 设为 `/api`，由网关转发并去掉该前缀。仅直接访问 3000 端口的静态前端不能替代完整的网关配置。

### 2. 构建并启动

在项目根目录执行：

```bash
cd docker
docker compose up -d --build
docker compose ps
```

旧版 Compose 可使用 `docker-compose` 替代 `docker compose`。启动后通过配置好的域名访问网关。首次构建需要下载前后端依赖，耗时取决于网络和缓存。

### 3. 日志与停止

以下命令在 `docker/` 目录执行：

```bash
docker compose logs -f --tail=100 llmops-api llmops-celery
docker compose logs -f --tail=100 llmops-nginx
docker compose down
```

持久化数据通过相对目录绑定到 `docker/volumes/`，包括 PostgreSQL、Redis、Weaviate 及应用存储。停止容器不会自动删除这些目录；迁移或升级前应备份数据库与存储数据。

## 数据库初始化与迁移

Compose 在空 PostgreSQL 数据目录首次初始化时执行 `docker/postgres/init.sql`，创建 `uuid-ossp` 扩展。API 容器设置 `MIGRATION_ENABLED=true` 时，入口脚本会执行数据库迁移。

新建本地开发数据库时，需先由数据库管理员创建数据库并执行上述 SQL，再应用迁移。Windows 在项目根目录执行：

```powershell
cd api
.\venv\Scripts\python.exe -m flask --app app.http.app db upgrade
cd ..
```

迁移会修改 `api/.env` 指向的数据库。连接已有虚拟机环境时，先确认迁移版本与目标数据库，避免将开发变更误应用到共享环境。

## 开发检查与测试

前端命令在 `ui/` 目录执行：

```powershell
npm.cmd run type-check
npm.cmd run build
npm.cmd run test:unit -- --run
```

`npm.cmd run lint` 只检查；`npm.cmd run lint:fix` 和 `npm.cmd run format` 会修改源码，分别执行自动修复和格式化。

后端命令在 `api/` 目录执行：

```powershell
.\venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\venv\Scripts\python.exe -m pytest
```

后端测试会导入完整应用，需要可用的环境配置和外部依赖。现有 `test/conftest.py` 包含固定的历史登录令牌，运行相关接口测试前需更新测试凭据与测试数据；不要将其视为无需配置即可通过的独立测试套件。测试应连接专用开发服务。

## 常见问题

| 现象 | 检查与处理 |
| --- | --- |
| GitHub 提示 `Invalid Redirect URI` | 检查 OAuth App 与 `.env` 的 Client ID、回调地址是否对应；修改后重启 API 并重新从登录页发起授权 |
| 模型返回 `403`、`pre_consume_token_quota_failed` | 检查模型平台中当前密钥的可用额度和权限；必要时更换有效密钥及 API 地址，重启 API 和 worker |
| 建议问题或会话摘要失败 | 检查 `UTILITY_MODEL`（默认 `gpt-6-luna`）及 Responses API 权限；这些功能不再硬编码旧模型 |
| 前端仍访问旧域名 | 检查 `ui/.env.development.local` 和 `VITE_API_PREFIX`，随后重启 Vite；部署的前端配置在构建时写入 |
| API 无法连接数据库或 Redis | 检查地址、端口、密码和虚拟机防火墙；Windows 不能直接解析 Compose 内部服务名 |
| Weaviate 初始化失败 | 同时检查 8080、50051 端口以及 API Key |
| 上传成功但文档一直处理中 | 检查 Celery worker 是否启动，以及 API 与 worker 的 Redis broker 配置是否一致；再检查任务日志和外部模型、存储服务 |
| Windows 缺少 `magic` 或 DLL | 在项目虚拟环境中安装 `requirements-windows.txt` |
| 5172 端口被占用 | 停止对应开发服务，或统一调整前端端口与 OAuth 回调地址 |
| 请求 `/ping` 返回 `unauthorized` | 当前 `/ping` 路由需要登录，不能作为匿名健康检查；需携带有效 Bearer Token |

本地应用日志位于 `api/storage/log/`。如果采用后台重定向启动，终端输出可能另存在 `api/tmp/dev/`；直接运行 `dev.ps1` 时查看对应终端输出。

## 配置与许可证

环境文件、第三方密钥、数据库密码及 TLS 私钥属于部署配置，不应作为示例公开。Compose 凭据通过环境变量注入；部署前复制 `docker/.env.example` 为 `docker/.env` 并填写。已有本机部署值已保存在忽略提交的 `docker/.env`，TLS 证书和私钥也不纳入代码提交。

当前仓库未包含项目级 `LICENSE` 文件或明确的开源授权声明。第三方依赖及随附资源各自的许可仍由其来源规定。


## 兼容性审计与更新（2026-11-30）

本轮审计覆盖启动链路、模型与媒体调用、OAuth、文档解析、聊天流、任务生命周期、代码节点和前端构建工具。主要改动如下：

| 检查项 | 已完成的处理 |
| --- | --- |
| 前端事件流 | 完整行缓冲、跨 UTF-8/CRLF 分片、多行 data、读流异常与资源释放；纠正 `agent_end` 事件名 |
| 请求与鉴权 | 独立请求头，退出登录后不复用旧令牌；错误分支立即拒绝 Promise；超时请求会实际中止；上传与流式 JSON 错误可见 |
| GitHub OAuth | 浏览器绑定 state、后端签名及十分钟时效检查；处理私有/未验证邮箱与空名字，补充网络超时 |
| 辅助文本模型 | 标题、摘要、提示词优化和自动创建应用使用统一 `UTILITY_MODEL`；新应用默认 GPT-6 Luna，辅助智能体仍为 GPT-6.1 Terra |
| 绘图与应用图标 | 已下线的 DALL·E 3 调用迁移至 GPT Image；处理 base64 图片，兼容历史工具 ID/尺寸；图标失败时允许使用默认图标继续创建应用 |
| 音频 | 转录默认 `gpt-transcribe`；朗读默认 Realtime `gpt-realtime-2.1-mini`，以 PCM 分片传到浏览器；修复播放分片、连接释放和停止合成 |
| 系统提示词 | 清理虚构工具名、冗长旧样例和输出格式冲突；明确参考数据边界、证据、不确定性、异步提交与完成的区别；允许自定义系统提示词实际生效 |
| Agent 执行 | 修复迭代边界、短回答丢失、普通 JSON 被误判为工具、队列创建竞态及结束/断开后的清理；工作线程异常立即反馈，取消后不再开始后续工具 |
| 文档解析 | 数字 PDF、DOCX、XLSX/XLS、PPTX 使用原生读取器；HTML 排除脚本；URL 下载保留正确扩展名；旧 DOC 给出转换要求 |
| 代码节点 | 默认停用宿主执行；仅允许无网络、只读、非 root、限制 CPU/内存/PID 的一次性 Docker 执行器；不可用时拒绝执行 |
| 服务与错误处理 | 服务按需加载解除循环导入；增加匿名 `/health` 存活检查；API 错误保持 JSON，减少传输层调试日志 |
| 前端与容器 | Vite 8.4、Vitest 5.1、ESLint 10 扁平配置、兼容的 TypeScript/vue-tsc、ECharts 6；npm 锁文件构建；Python 3.11/Node 24；关闭 TLS 1.1 |

### 新增配置

```dotenv
UTILITY_MODEL=gpt-6-luna
UTILITY_REASONING_EFFORT=low
MODEL_REQUEST_TIMEOUT=60
IMAGE_GENERATION_MODEL=gpt-image-2.6-flare
TRANSCRIPTION_MODEL=gpt-transcribe
SPEECH_API_MODE=realtime
SPEECH_MODEL=gpt-realtime-2.1-mini
WORKFLOW_CODE_TIMEOUT=5
```

Realtime 默认使用 `OPENAI_API_BASE` 同主机的 WebSocket `/realtime`；可通过 `REALTIME_API_BASE` 配置独立的 HTTPS/WSS 基础地址（包含 `/v1`，不包含 `/realtime`）。浏览器不接触供应商 API Key。旧配置的部分音色映射至 Realtime 对应音色。只支持旧 Speech API 的供应商可临时设置 `SPEECH_API_MODE=speech` 与 `LEGACY_SPEECH_MODEL=tts-1`，但旧接口有下线期限，不能作为长期替代。

本地更新后重新安装依赖并重启三个开发终端：

```powershell
.\api\venv\Scripts\python.exe -m pip install -r api/requirements-windows.txt
npm.cmd ci --prefix ui
```

前后端需要同步更新；旧 GitHub 授权页面不包含新 state，必须从登录页重新发起。容器部署应在 `docker/` 中运行 `docker compose up -d --build`。本轮未执行数据库迁移，也未替换现有嵌入模型或重建向量数据。

### 验证范围与仍需注意的事项

- 后端 33 项回归、前端 11 项测试、ESLint、类型检查和生产构建均通过；npm audit 当前报告 0 个已知漏洞。构建仍提示部分分块超过 500 kB，可继续做性能拆分；完整 Flask 应用可导入，`/health` 返回成功，未知路由返回 JSON 404，OAuth 链接包含签名 state。
- 当前配置的模型中转已实测 Terra 流式文本/工具闭环、辅助模型结构化输出和 Realtime 音频分片。图像与 COS 上传、真实 GitHub 交互登录、各工具的第三方账号权限没有逐一进行线上写入验收。
- 本机没有 Docker，两个 Dockerfile 与 Compose 已更新并静态核对，但没有在本机实际构建镜像或更新虚拟机部署。
- PDF 扫描件仍需独立 OCR；默认镜像支持数字文档。`.doc` 需转成 `.docx` 或使用带 LibreOffice 的 `api/Dockerfile-unstructured`；该历史文件名对应的镜像现在不包含 OCR。
- Python 代码节点当前默认关闭，不能回退到宿主 Python；配置隔离执行器后才可使用。模板节点只支持变量、下标与基础过滤器，不支持函数、属性、循环和运算。执行与轮换配置见 [安全修复与运维](docs/security-hardening.md)。
- LangChain 0.2、现有 LangGraph、Weaviate 与数据库依赖仍保持兼容版本，本轮通过适配层解决接口失效，没有将全部核心框架盲目切换至 v1 或改变线上存储结构。老式 ReAct 是不支持原生工具调用模型的兼容路径，原生工具调用模型优先使用 FunctionCallAgent。
- 现有 `api/test/conftest.py` 通过 `TEST_ACCESS_TOKEN` 读取集成测试令牌，仍需有效测试账号/数据；本轮新增回归使用 `api/tests_unit`，避免依赖该过期令牌。前端旧的动态 API/工作流字段仍允许 `any`，不代表已经完成所有类型建模。

官方依据：[OpenAI 下线公告](https://developers.openai.com/api/docs/deprecations)、[图像生成](https://developers.openai.com/api/docs/guides/image-generation)、[转录](https://developers.openai.com/api/docs/guides/speech-to-text)、[Realtime 对话](https://developers.openai.com/api/docs/guides/realtime-conversations)、[Vite 支持版本](https://vite.dev/releases)、[LangChain v1 迁移说明](https://docs.langchain.com/oss/python/migrate/langchain-v1)。

### 本地后端启动耗时

嵌入服务已改为进程内单例并在首次嵌入请求时初始化；避免启动期间重复创建 15 套 OpenAI 客户端、反复加载证书。此机器单次应用初始化实测从约 39.6 秒降至 9.1 秒，具体耗时随磁盘缓存、杀毒软件和机器性能变化。首次嵌入请求仍需创建一套客户端；模型、缓存命名空间和 TLS 验证保持原有行为。

默认开发命令保留自动热重载，Flask 初次启动会初始化父、子进程。临时测试可以关闭热重载，避免这次重复初始化：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\dev.ps1 api -NoReload
```

关闭热重载后，修改 Python 代码需手动重启；日常开发继续使用不带 `-NoReload` 的原命令。

### 广场内容与创建、编辑权限

项目提供工作区角色和成员管理，入口为设置 → 成员。每个账号默认拥有自己的工作区，加入他人的工作区后可通过侧栏切换。广场展示内置资源，其模板目录仍通过代码维护，工作区管理员不能直接编辑广场目录。

| 页面 | 登录用户可以执行的操作 | 内容维护方式 |
| --- | --- | --- |
| 应用广场 `/store/apps` | 浏览、搜索、添加到自己的工作区；副本可在工作区编辑 | 内置模板位于 `api/internal/core/builtin_apps/builtin_apps/*.yaml`，分类位于相邻 `categories/categories.yaml`；修改后重启 API/worker，容器部署需重新构建 |
| 插件广场 `/store/tools` | 浏览内置工具；“创建自定义插件”跳转个人工作区 | 内置插件位于 `api/internal/core/tools/builtin_tools/providers/`，通过 `providers.yaml`、各目录 `positions.yaml`、工具 YAML 和 Python 实现维护 |
| 工作区应用 `/space/apps` | 创建及编辑自己拥有的应用 | 后端通过 `account_id` 校验归属；广场副本的修改不会改变内置模板 |
| 工作区插件 `/space/tools` | 创建及编辑自己拥有的自定义 API 插件 | 后端通过 `account_id` 校验归属；自定义插件不会自动上架插件广场 |

在线维护和上架广场内容还需要实现独立的广场管理接口与页面；工作区权限不等于全站运营权限。

### 工作区模型供应商与成员

登录后在左下角打开「设置」，或访问以下地址（`/apps` 会跳转至 `/space/apps` 并保留参数）：

- 模型供应商：`http://localhost:5172/apps?action=showSettings&tab=provider`
- 成员管理：`http://localhost:5172/apps?action=showSettings&tab=members`

模型供应商支持 OpenAI、DeepSeek、月之暗面、通义千问和 Ollama。配置基础地址与 API Key 后保存，新请求立即使用当前工作区的配置，无需修改后端环境变量。API Key 加密存储且接口不回显；编辑时留空保留原密钥。测试连接只读取 `/models`（Ollama 为 `/api/tags`），不生成付费内容；测试通过不代表所有模型、图像或语音接口都可用。OpenAI 可选择自动协议、Responses 或 Chat Completions，并指定辅助 Agent 和摘要/标题模型。普通应用仍使用各自选择的模型，供应商配置不会自动扩展模型目录。

聊天、工作流、辅助 Agent、知识库索引和多媒体调用使用对应工作区的凭据；已发布应用和 OpenAPI 使用发布者工作区凭据。辅助 Agent 的历史按用户与工作区隔离。知识库当前固定 `text-embedding-3-small`，更换基础地址时应确认 Embedding 的维度和语义兼容性，必要时重建索引。

成员管理通过完整注册邮箱添加现有账号，直接生效，不发送邀请邮件。成员重新加载页面后可通过侧栏选择加入的工作区。现有资源继续属于原所有者，通过工作区共享，无需复制；用户的账号资料与个人对话保持独立。

| 角色 | 权限 |
| --- | --- |
| 所有者 | 全部工作区权限；授予、修改或移除管理员；不能修改或移除自己 |
| 管理员 | 管理资源、模型与插件连接、API Key；添加、修改、移除编辑者和只读成员 |
| 编辑者 | 管理应用、知识库和工作流；使用已配置工具；不能管理密钥与成员 |
| 只读成员 | 查看资源、运行已发布应用；不能修改资源或调用可创建应用的辅助 Agent |

服务端每次请求都会校验 `X-Workspace-Id` 与成员关系，移除后后续工作区请求立即被拒绝。已分发的公开应用链接、API Key 是独立访问凭证，移除成员不会自动撤销，应按需重新生成。权限控制只针对工作区，不授予全站广场目录维护权。

部署前执行数据库迁移，并在 API 与 worker 配置相同的环境变量：

```powershell
Set-Location api
.\venv\Scripts\python.exe -m flask --app app.http.app db upgrade
```

| 环境变量 | 说明 |
| --- | --- |
| `SETTINGS_ENCRYPTION_KEY` | 独立随机密钥，用于模型凭据加密；须备份且 API/worker 一致，丢失后需重新填写凭据 |
| `MODEL_PROVIDER_ALLOWED_HOSTS` | 逗号分隔的精确主机白名单；配置本机 Ollama 可填写 `127.0.0.1`，默认拒绝内网地址 |
| `ALLOW_ENV_MODEL_FALLBACK` | 默认 `false`，未配置工作区不得使用部署环境的模型密钥；旧部署迁移期可显式设置 `true` |

本地开发环境已保留环境配置回退以兼容原有调用；新部署建议保持默认关闭，并在网页配置所需供应商。显式停用供应商后不会回退。`docker/.env.example` 与 `api/.env.example` 提供了配置项；修改加密密钥或白名单后需重启 API 和 worker。供应商请求会检查并固定解析地址，禁止将凭据转发至其他来源的重定向。

图标兼容：模型与内置插件 SVG 接口固定返回 `image/svg+xml`，避免 Windows MIME 注册表影响；应用广场图标随前端发布在 `ui/public/icons/apps/`，不再依赖历史对象存储。更改内置应用图标配置后需重启 API，已复制到工作区的历史应用图标不会自动更新。

### Dify 模板与官方工具适配（2026-12-01）

已检查 Dify 推荐目录与官方插件仓库，并将第一批兼容项接入本项目的 `/store/apps` 和 `/store/tools`。Dify 的 `/explore/apps` 与 `/tools` 是其自身前端路由，本项目仍使用原有路由及 `/builtin-apps`、`/builtin-tools` API，不依赖另行部署 Dify。

新增应用共 7 个：单页网站生成器、Python 代码修复助手、代码讲解助手、文章对比评审、SQL 生成助手、代码语言转换助手、前端模拟面试官。现在应用广场共 9 个模板。原始表单变量转换为聊天消息输入，默认使用本项目的 `gpt-6-luna`；不绑定外部插件、数据集或工作流。代码和 SQL 模板只生成/讲解内容，不执行代码或连接数据库。

| 新增插件提供商 | 可调用工具 | 使用条件 |
| --- | --- | --- |
| 数学计算 | `eval_expression` | 本地运行，有限算术运算，不使用 eval |
| JSON 处理 | `parse` | 本地运行，仅字段、数组下标和通配符 JSONPath |
| 正则提取 | `regex_extract` | 本地运行，50ms 执行时限、最多 100 项结果 |
| arXiv 论文 | `arxiv_search` | 无需密钥，需要访问 arXiv API |
| Crossref 学术检索 | `query_title`、`query_doi` | 无需密钥，需要访问 Crossref API |
| Hacker News | `get_top_stories`、`get_story_info` | 无需密钥，需要访问 Firebase API |

插件广场现有 13 个提供商，本轮增加 6 个提供商、8 个工具。API 请求使用固定公开端点、连接/读取超时、不跟随重定向、2MB 响应限制；不会自动抓取结果中的网页地址。网络服务仍可能发生限流或暂时不可达，调用异常会由 Agent 现有工具错误处理反馈。

来源信息保留在仓库中，不在广场卡片单独展示。版本、模板 ID、来源路径与目录校验值保存在 `third_party/dify/catalog-manifest.json`。完整许可证和适配说明位于 `third_party/dify/`。应用模板来自 Dify 带附加条件的许可证，不能将它等同于标准 Apache-2.0；公开分发或商业部署前应核对随附条款。官方插件仓库许可证为 Apache-2.0，适配器及本地图标已区分来源。没有复制 Dify 前端、插件守护进程或工作流引擎。

原目录中依赖 Dify 图节点、外部知识库、特定凭据或执行环境的模板未作为可用模板导入。其他需密钥的官方插件（如 Tavily、Firecrawl、飞书、Notion、GitHub 等）本轮未上架；当前配置模型和密钥不能替代这些服务的凭据。

可复现构建目录（会下载已固定版本的上游来源，不修改工作区里的用户应用）：

```powershell
.\api\venv\Scripts\python.exe scripts/import-dify-catalog.py
```

更新后重启 API 和 worker，刷新前端即可看到新目录；无需数据库迁移。自动化验证包括模板复制到工作区、工具参数类型、危险算术与正则输入、网络响应限制及来源链接；本轮也实测了 arXiv、Crossref 标题/DOI 和 Hacker News 查询，模型端到端问答未逐个调用验收。

### MCP 服务接入（2026-12-01）

访问 `http://localhost:5172/store/tools?category=mcp`，也兼容 `/tools?category=mcp` 跳转。插件广场顶部新增“MCP 服务”分类。每个账号独立管理自己的服务，支持添加、测试连接、编辑、同步工具、启用/停用、查看工具参数和删除。

1. 点击“添加 MCP 服务”，填写名称、完整 MCP 端点地址和传输协议。默认选择 Streamable HTTP；旧 `/sse` 服务使用 SSE。
2. 如服务需要鉴权，在请求头填写 JSON，例如 `{"Authorization":"Bearer YOUR_TOKEN"}`。不支持自动 OAuth 授权，需使用服务方提供的有效凭据。
3. 测试连接后保存。测试和同步只发现工具，不执行任何工具。成功同步后，在应用配置或工作流工具节点的“自定义插件”列表中选择需要的 MCP 工具。
4. 修改服务后可同步更新工具；未删除的同名工具保留 ID。连接或工具定义校验失败时保留旧配置。停用/删除后，后续调用会被拒绝，正在远程执行的操作不保证撤销。

可用于连接测试的公开示例为 `https://docs.dify.ai/mcp`，使用 Streamable HTTP、无需请求头；其工具能力及可用性由服务方维护。本轮已实测发现 3 个工具，并调用只读 `search_dify_docs`。没有默认替用户保存任何外部服务或调用其写入工具。

服务复用 `api_tool_provider` 与 `api_tool` 作为持久化目录，并以独立 MCP 标记识别；不需要新增数据库表或迁移。普通 API 插件编辑入口不允许覆盖 MCP 配置；个人工作区的 API 插件管理列表与 MCP 管理分开，应用/工作流的工具选择器可看到已启用的 MCP 工具。

新增环境变量（已为本机忽略的 `api/.env` 生成独立随机加密密钥，未输出密钥）：

| 变量 | 用途 |
| --- | --- |
| `MCP_ENCRYPTION_KEY` | 独立高熵随机密钥；保存凭据前必须配置，API 与 worker 需完全一致，并在重启/重新部署时保持稳定 |
| `MCP_ALLOWED_HOSTS` | 逗号分隔的精确主机白名单，用于部署管理员放行内网/本机 MCP 服务，例如 `127.0.0.1,192.168.10.19,mcp.internal.example`；默认不放行 |

请求头与完整端点地址（含可能的查询参数）加密保存；查询接口只返回不带查询参数的地址和请求头名称。编辑时 URL 留空保留原地址，“保留已保存的请求头”不回传明文。加密密钥改变后不能解密旧配置，页面会要求重新填写地址和请求头。Compose 已将上述变量传入 API/worker；容器部署时需在 `docker/.env` 或宿主环境设置，不能指望容器自动读取本机 `api/.env`。

连接保护：HTTP(S) 地址校验、DNS 地址检查与连接 IP 固定、HTTPS 主机证书校验、不跟随重定向，SSE 消息端点必须同源；不使用环境代理。仅将可信且允许这些调用的服务加入白名单，配置最小权限凭据。应用发布后，其访问者也可能通过 Agent 触发所绑定工具，不能将写入权限视为只授予应用作者。

边界：当前是远程 MCP **客户端**接入，不是把本项目发布成 MCP Server。不执行 stdio 命令，不提供自动 OAuth、sampling、roots、elicitation 或持久会话恢复。单服务最多 200 个工具/10 页，单响应最多 2MB，输入最多 100KB；5-60 秒请求超时，握手及操作共享两倍超时预算。支持基础类型、嵌套对象/数组和本地 `$ref`；拒绝外部 Schema 引用、动态引用和 `patternProperties`。工作流原有表单只支持标量，MCP 对象/数组参数可填写 JSON 文本；Agent 仍使用原生 JSON Schema。工具调用不会自动重试，避免重复写入；网络失败不能证明远程操作未执行。

新增依赖已安装到本地虚拟环境，其他环境更新命令：

```powershell
.\api\venv\Scripts\python.exe -m pip install -r api/requirements-windows.txt
```

随后重启 API、worker 和前端。新增 MCP 测试覆盖两种传输、HTTP/SSE 响应、工具分页、加密脱敏、账号归属、停用撤销、稳定工具 ID、失败同步、嵌套参数、后台线程上下文、加密密钥轮换恢复及输入/响应限制。持久化回归使用隔离测试存储，没有向虚拟机业务数据库写入测试服务；完整模型端到端对话和远程 OAuth 服务不在本轮验收范围。

发布前已清理当前版本中的部署凭据、示例硬编码访问令牌和受跟踪 TLS 私钥。历史版本中曾出现的密钥仍需由对应服务轮换；仅删除当前文件不等于清除历史记录。

### Responses 流中断的处理

`Responses 流意外中断，未收到 response.completed` 表示本次上游响应未被确认完成，不能仅凭 HTTP 200 或 `[DONE]` 判定生成成功。SQLAlchemy 的 LegacyAPIWarning 和 LangChainBetaWarning 不会导致该异常。

适配器现在兼容末尾缺少空行的 SSE 完成事件、只返回最终结果的事件流，以及服务忽略 `stream=true` 而返回完整 JSON 的情况。收到合法完成事件后立即结束读取，避免结束后的断连接被误报。如果流中没有任何文本或工具调用输出，则最多使用同模型、同参数发起一次非流式恢复；恢复请求关闭 SDK 自动重试。已经产生部分文本或工具调用时不自动重发，防止重复显示和不完整工具调用被误执行。明确的失败、额度错误或 incomplete 仍会立即报错。

新增日志仅记录模型、事件数量、最后事件类型、是否产生输出及上游 request ID，不记录请求正文、密钥或生成的推理内容。上游持续断流仍可能失败，此时应检查模型服务/中转状态并重新发送请求。完整回归已覆盖上述边界条件，不能将本地兼容处理视为对第三方网络可用性的保证。
