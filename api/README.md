# LLMOps API 接口文档

本文按当前后端实现整理，最后核对日期：2026-12-02。覆盖控制台、工作区、模型供应商、成员、应用、工具、知识库、工作流、会话、多媒体和开放 API。路由、请求和响应字段的完整参考见本文后半部分。

## 目录

- [接入与响应约定](#接入与响应约定)
- [鉴权与工作区权限](#鉴权与工作区权限)
- [常用调用流程](#常用调用流程)
- [工作区设置](#工作区设置)
- [MCP 服务](#mcp-服务)
- [模型目录与工具](#模型目录与工具)
- [应用配置与发布](#应用配置与发布)
- [文件与知识库](#文件与知识库)
- [工作流与模板](#工作流与模板)
- [SSE 流式协议](#sse-流式协议)
- [开放 API 与 WebApp](#开放-api-与-webapp)
- [分析与平台回调](#分析与平台回调)
- [故障排查](#故障排查)
- [完整路由目录](#完整路由目录)
- [请求字段参考](#请求字段参考)
- [响应字段参考](#响应字段参考)

## 接入与响应约定

| 场景 | 基础地址 |
| --- | --- |
| Windows 本地开发 API | `http://127.0.0.1:5001` |
| 本地前端 | `http://localhost:5172`，不是 API 地址 |
| Compose 经 Nginx | `https://<部署主机>/api`；Flask 内部路径不带 `/api` |

本文所有路径均相对 API 基础地址。`/apps?action=showSettings&tab=provider` 是前端页面路由，供应商 API 是 `/settings/providers`，两者不可混用。

普通 POST 使用 `Content-Type: application/json`；上传使用 `multipart/form-data`，字段名为 `file`，boundary 由客户端生成。UUID 使用字符串，时间戳以秒为单位，latency 为秒。本项目修改、删除大多使用 **POST**；不要自行改用 PATCH/DELETE。路由目录省略框架自动生成的 HEAD/OPTIONS。

普通 JSON 响应：

```json
{"code":"success","message":"","data":{"id":"<uuid>"}}
```

| code | 含义 |
| --- | --- |
| success | 成功；仅返回消息的操作通常 data={} |
| validate_error | 字段校验失败，data 可为字段名到错误列表的映射 |
| unauthorized | 缺少或无效登录凭证 |
| forbidden | 角色、工作区或资源权限不足 |
| not_found | 资源不存在 |
| fail | 其他业务失败或服务异常 |

**业务异常、表单验证失败通常仍返回 HTTP 200，客户端必须检查 code。** 框架级 HTTPException 保留对应 404/401/403 等状态；未捕获异常返回 HTTP 500 和通用消息，堆栈仅在服务端日志。图片与 SSE 不使用上述 JSON 外壳。

分页参数：current_page 默认 1，范围 1–9999；page_size 默认 20，范围 1–50；支持搜索的接口额外接收 search_word。分页响应的 data：

```json
{"list":[],"paginator":{"current_page":1,"page_size":20,"total_page":0,"total_record":0}}
```

消息分页另接收 created_at 时间游标，默认 0 表示首次不限定时间。WebApp 会话列表、内置目录和 MCP 列表直接返回数组，不使用 paginator。

## 鉴权与工作区权限

登录后控制台接口携带：

```http
Authorization: Bearer <access_token>
X-Workspace-Id: <workspace_owner_uuid>
```

JWT 当前默认有效期为 8 小时，且须存在于 Redis 活跃会话中。POST /auth/logout 撤销当前会话；修改密码撤销账号全部旧会话，需要重新登录。旧版无会话 JWT 不再兼容。登录按 IP/账号限流；昂贵接口默认每分钟每用户 20 次、每日每工作区 1000 次、并发 3 个，上传另有每日 256MB 请求大小额度。达到限额返回 HTTP 429，Redis 安全校验不可用时拒绝放行。详见 [安全修复与运维](../docs/security-hardening.md)。

X-Workspace-Id 可省略，默认个人工作区；GET `/settings/workspaces` 返回可选工作区。当前工作区 ID 等于所有者账号 ID，每次请求校验成员关系。账号资料与登录身份始终对应真实用户。

| 角色 | 权限 |
| --- | --- |
| owner | 工作区资源、凭据、成员；唯一可授予或修改管理员角色 |
| admin | 资源、模型/API/MCP 凭据、API Key；管理 editor/viewer |
| editor | 管理应用、知识库、工作流并调试；不能管理成员和凭据 |
| viewer | 查看资源、运行已发布 WebApp；不能修改定义、导入模板或调用可创建应用的辅助 Agent |

API Key 管理、微信公众号配置、MCP 管理（包括 GET）、API 插件原始配置与写入仅限 owner/admin。普通工具列表/详情可供成员使用，非管理角色不会获得 API 插件的请求头密钥。个人账号、登录/OAuth 不因工作区切换而改变。

`/openapi/chat` 使用独立 API Key；微信回调按微信签名协议处理。**当前 WebApp API 仍要求登录 JWT**，URL 中的 token 只是应用标识，不能仅凭 token 匿名聊天。

## 常用调用流程

所有示例中的占位符均需替换，勿将生产凭据写入文档。

```bash
curl -X POST 'http://127.0.0.1:5001/auth/password-login' \
  -H 'Content-Type: application/json' \
  -d '{"email":"user@example.com","password":"Example123"}'
curl 'http://127.0.0.1:5001/settings/workspaces' \
  -H 'Authorization: Bearer <access_token>'
```

登录返回 data={access_token,expire_at}。GitHub OAuth：GET `/oauth/github` 获取 redirect_url；浏览器完成授权后，将回调 code、state POST 至 `/oauth/authorize/github`，保留该流程的 Cookie。没有独立邮箱自助注册路由；添加成员要求目标账号已注册。

Windows PowerShell 可使用 curl.exe，或：

```powershell
$base = 'http://127.0.0.1:5001'
$body = @{email='user@example.com'; password='Example123'} | ConvertTo-Json
$login = Invoke-RestMethod "$base/auth/password-login" -Method Post -ContentType 'application/json' -Body $body
$headers = @{Authorization="Bearer $($login.data.access_token)"}
Invoke-RestMethod "$base/settings/workspaces" -Headers $headers
```

开发应用的顺序：登录 → 选择工作区 → 配置供应商 → GET `/language-models` → POST `/apps` → 读写 draft-app-config → conversations 调试 → publish → 获取 published-config。开放 API 调用前另需创建 API Key。

## 工作区设置

### 成员

| 方法与路径 | 请求 / data |
| --- | --- |
| GET /settings/workspaces | 返回 [{id,name,role}] |
| GET /settings/members | 返回 {workspace_id,role,members:[{id,name,email,avatar,role}]} |
| POST /settings/members | {email,role}；新增或更新角色，返回更新后的成员结构 |
| POST /settings/members/remove | {email}；返回更新后的成员结构 |

email 去空格并忽略大小写匹配现有账号。role 为 admin/editor/viewer，默认 viewer。不能修改或移除 owner，不能修改自己的成员角色；admin 只能管理 editor/viewer。直接加入，不发邮件。移除不自动撤销另行分发的 API Key/WebApp token。

### 模型供应商

provider 为 openai/deepseek/moonshot/tongyi/ollama。GET `/settings/providers` 返回 {role,providers:[...]}，每项含 provider,label,configured,needs_reconfigure,base_url,enabled,api_key_configured,api_mode,assistant_model,utility_model,embedding_model；不返回密钥。

保存：POST `/settings/providers/{provider}`；测试：POST `/settings/providers/{provider}/test`；删除：POST `/settings/providers/{provider}/delete`。

| 字段 | 类型 | 约束 |
| --- | --- | --- |
| base_url | string | HTTP(S)，最多 1000 字符；不带用户密码/query/fragment；新配置省略时用供应商默认地址 |
| api_key | string | 新建必填，Ollama 可空；最多 4000 字符，无空白/非 ASCII；编辑空值保留旧密钥 |
| enabled | boolean | 默认 true；停用后不回退环境密钥 |
| api_mode | string | auto/responses/chat_completions，默认 auto；作用于 OpenAI 适配器 |
| assistant_model | string | OpenAI 辅助 Agent 模型；可空，最多 120 字符 |
| utility_model | string | OpenAI 摘要、标题等任务模型；可空，最多 120 字符 |
| embedding_model | string | 仅空字符串或 text-embedding-3-small |

```json
{"base_url":"https://api.openai.com/v1","api_key":"<provider_api_key>","enabled":true,"api_mode":"auto","assistant_model":"gpt-6.1-terra","utility_model":"gpt-6-luna"}
```

保存/删除返回完整供应商列表；测试返回 {models:["model-id"]}，最多 200 项。测试只读取 /models（Ollama 为 /api/tags），不生成内容，也不保证全部模型/多媒体接口可用。保存不强制测试通过，网页配置不自动扩展应用模型目录。

SETTINGS_ENCRYPTION_KEY 用于加密，API/worker 必须一致。ALLOW_ENV_MODEL_FALLBACK 默认 false；显式开启后，未配置工作区可使用部署环境密钥。内网/Ollama 需 MODEL_PROVIDER_ALLOWED_HOSTS 精确主机白名单。新请求立即采用工作区配置，已发布应用使用发布者凭据。

## MCP 服务

管理仅限 owner/admin，JSON 请求最多 100KB。只支持远程 streamable_http/sse，不接受 stdio 或本地命令。

| 字段 | 规则 |
| --- | --- |
| name | 保存必填，1–30 字符，工作区内不可重名 |
| description | 最多 1000 字符，可空 |
| url | 新建必填，最多 2000 字符；编辑省略/空值保留旧地址 |
| headers | 对象，例如 {"Authorization":"Bearer <token>"}；编辑省略/null 保留旧值，{} 清空 |
| transport | streamable_http（默认）或 sse |
| timeout | 整数，默认 30，5–60 秒 |
| enabled | boolean，保存默认 true；toggle 必填 |
| id | UUID，仅 /test 可选，复用已有服务凭据 |

创建/编辑先远程发现工具，再保存；失败不覆盖旧配置。sync 重新发现，toggle 仅启停，停用后已有应用/工作流也不可调用。

列表与保存/同步/启停返回的服务对象含 id,name,description,url,has_url_query,transport,timeout,enabled,needs_reconfigure,header_names,tool_count,tools,updated_at。tools 项为 {name,description,inputSchema}。url 不回显 query，headers 不回显值。测试返回 {tool_count,tools}，删除返回 data=null。

使用独立 MCP_ENCRYPTION_KEY 和 MCP_ALLOWED_HOSTS；与模型供应商配置互不替代。全部具体路径见完整路由目录。

## 模型目录与工具

GET `/language-models` 返回供应商数组，每项含 name,position,label,icon,description,background,support_model_types,models。models 项含 model_name,label,model_type,features,context_window,max_output_tokens,attributes,parameters 等元数据；parameters 描述参数名、类型、默认值、范围和 options。GET `/language-models/{provider_name}/{model_name}` 返回单个模型元数据。目录表示可选模型定义，不表示当前工作区密钥已授权这些模型。

GET `/builtin-tools` 返回提供者及其 tools，工具含 name,label,description,params,inputs。params 是管理员/开发者的工具设置，inputs 是运行时入参；两者不能混用。详情接口返回 provider 与工具元数据，categories 返回 category/name/icon。图标接口公开返回二进制。GET `/builtin-apps` 返回内置模板数组，可用 builtin_app_id 添加副本到当前工作区，不会修改广场原模板。

普通 API 工具创建/修改接收 name、icon、openapi_schema、headers；headers 是 **数组** `[{"key":"Authorization","value":"Bearer <token>"}]`，与 MCP 的 headers 对象格式不同。openapi_schema 是 **JSON 字符串**，不是嵌套对象；使用本项目的简化协议，不是完整 OpenAPI 3 规范。

先将以下对象 JSON 序列化为字符串，再放入 openapi_schema；可通过 validate-openapi-schema 接口验证后保存：

```json
{"server":"https://api.example.com","description":"查询示例服务","paths":{"/search":{"get":{"operationId":"search","description":"按关键词查询","parameters":[{"name":"q","in":"query","description":"关键词","required":true,"type":"str"}]}}}}
```

仅解析 get/post；operationId 不可重复。parameters 必须含 name,in,description,required,type；in 可为 path/query/header/cookie/request_body，type 为 str/int/float/bool。新建/修改返回成功消息，不返回 provider_id，可从分页列表读取。API 工具列表 category=api 仅返回普通 API 工具，默认 all 包含可用 MCP 工具并排除已停用 MCP，search_word 按名称筛选；不要将 category=mcp 当作 MCP 专用过滤条件。MCP 管理应使用 /mcp-servers，不能用普通 API 插件编辑覆盖。

API Key 管理是独立模块：创建/修改提交 {is_active,remark}，备注最多 100 字符，启停提交 {is_active}。列表会返回 api_key 原文；这些响应只供管理员使用，避免记录到日志或暴露给普通成员。禁用或删除后该 Key 不可再用于开放 API。

## 应用配置与发布

基础信息：name 必填最多 40 字符，icon 为图片 URL，description 最多 800 字符。创建、复制返回 {id}。

POST draft-app-config 支持部分更新，至少包含以下一个字段。GET 结果含扩展元数据，不应直接原样回传。

| 字段 | 结构 / 限制 |
| --- | --- |
| model_config | {provider,model,parameters}，模型须在目录内，参数按模型元数据归一化 |
| dialog_round | 上下文轮数，整数 0–100 |
| preset_prompt | 人设提示词，最多 2000 字符 |
| tools | 最多 5 个 {type,provider_id,tool_id,params}；type 为 builtin_tool/api_tool；API/MCP 的 tool_id 使用工具名称 |
| workflows | 最多 5 个当前工作区已发布工作流 UUID |
| datasets | 最多 5 个当前工作区知识库 UUID |
| retrieval_config | {retrieval_strategy,k,score}；k 为整数 0–10，score 为浮点数 0–1（与 hit 接口范围不同） |
| long_term_memory | {enable:boolean} |
| opening_statement / opening_questions | 开场白最多 2000 字符 / 最多 3 个字符串问题 |
| speech_to_text | {enable:boolean} |
| text_to_speech | {enable,voice,auto_play}；voice 为 alloy/ash/coral/echo/fable/onyx/nova/sage/shimmer |
| suggested_after_answer | {enable:boolean} |
| review_config | {enable,keywords,inputs_config:{enable,preset_response},outputs_config:{enable}}；keywords 最多 100 个字符串，审核启用时不能为空 |

```json
{"preset_prompt":"你是一位严谨的知识库助手。","dialog_round":3,"model_config":{"provider":"openai","model":"gpt-6-luna","parameters":{"reasoning_effort":"low","max_tokens":8192}}}
```

读取草稿还含 id,provider_owner_id,updated_at,created_at，工具/知识库/工作流为扩展对象，不包含供应商密钥。修改草稿不立即影响线上；publish 才更新发布版本。fallback-history 只恢复到草稿，不自动发布。

published-config 返回 {web_app:{token,status}}；重新生成 token 要求已发布，旧链接失效。summary 是调试会话的长期记忆摘要，支持读写；清空调试会话使用专门的删除会话路由。

## 文件与知识库

上传接口 `/upload-files/file`、`/upload-files/image` 使用 multipart 的 file 字段，最大 15MB。通用文件返回上传记录（含 id），图片返回 {image_url}。上传后需用 upload_file_ids 创建文档才进入知识库。

- 文档：txt/markdown/md/pdf/html/htm/xlsx/xls/doc/docx/csv/pptx。
- 图片：jpg/jpeg/png/webp/gif/svg。
- audio-to-text：webm/wav，最大 25MB，返回 {text}。

```bash
curl -X POST 'http://127.0.0.1:5001/upload-files/file' \
  -H 'Authorization: Bearer <access_token>' -H 'X-Workspace-Id: <workspace_uuid>' \
  -F 'file=@./document.pdf'
```

检索测试 `/datasets/{dataset_id}/hit`：

```json
{"query":"如何重置密码？","retrieval_strategy":"hybrid","k":5,"score":0.5}
```

query 最多 200 字符，策略 semantic/full_text/hybrid，k 为 1–10，score 为 0–0.99。返回命中片段数组，含 id,dataset_id,document:{id,name,extension,mime_type},score,position,content,keywords,character_count,token_count,hit_count,enabled,disabled_at,status,error,updated_at,created_at。语义/混合检索依赖 Embedding 与 Weaviate，不直接生成回答。

创建文档接收 1–10 个上传 UUID，重复 ID 去重：

```json
{"upload_file_ids":["<upload_uuid>"],"process_type":"automatic"}
```

自定义分段示例：

```json
{"upload_file_ids":["<upload_uuid>"],"process_type":"custom","rule":{"pre_process_rules":[{"id":"remove_extra_space","enabled":true},{"id":"remove_url_and_email","enabled":true}],"segment":{"separators":["\n\n","\n",""],"chunk_size":500,"chunk_overlap":50}}}
```

automatic 使用默认规则；custom 需要两条预处理规则、非空 separators，chunk_size 100–1000，chunk_overlap 为 0 到 chunk_size 的一半。返回 {documents,batch}，由 Celery 异步处理；通过 documents/batch/{batch} 轮询。状态 waiting/parsing/splitting/indexing/completed/error；创建成功不代表索引完成。

片段创建/更新使用 {content,keywords}，keywords 省略时为空数组，最多 10 个字符串，自动去重。文档/片段启停使用 {enabled:boolean}。删除可能触发异步索引清理。

## 工作流与模板

基础字段 name、tool_call_name、icon、description。tool_call_name 最多 50 字符，匹配 `^[A-Za-z_][A-Za-z0-9_]*$`，工作区内不能重名；icon 可为 URL 或默认 `/icons/apps/workflow.svg`。

草稿为 {nodes,edges}。节点公共字段 id,node_type,title,description,position:{x,y}；UUID 与标题应唯一。类型 start/end/llm/tool/code/dataset_retrieval/http_request/template_transform。变量为 {name,type,required,description,value,meta}，type 为 string/int/float/boolean，value.type 为 literal/ref/generated；引用 content 为 {ref_node_id,ref_var_name}。边为 {id,source,source_type,target,target_type}。业务字段见 [节点源码](internal/core/workflow/nodes)，完整例子见 [演示模板](../examples/workflows/greeting.llmops.json)。

| node_type | 业务字段 / 输出 |
| --- | --- |
| start | inputs 定义流程入参，运行时传同名键值 |
| end | outputs 定义最终输出，通常引用上游变量 |
| llm | prompt、model_config（规范化返回中为 language_model_config）、inputs；输出 output |
| tool | type（规范化返回中为 tool_type）、provider_id、tool_id、params、inputs；输出 text |
| code | Python code、inputs、outputs，代码入口为 main(params) |
| dataset_retrieval | dataset_ids、retrieval_config、inputs；唯一必填输入 query，string 类型；输出 combine_documents |
| http_request | url、method、inputs；每个输入 meta.type 为 params/headers/body；method 为小写 get/post/put/patch/delete/head/options；输出 status_code/text |
| template_transform | template 使用 Jinja 模板，inputs 为模板变量；输出 output |

普通草稿保存采用宽松校验，可能过滤无效节点/连线，应重新读取确认；模板导入则严格拒绝结构损坏。不要将编辑画布的宽松保存成功当作可运行或可发布的证明。

debug 请求 Body 直接为开始节点输入，例如 {"name":"开发者"}，返回 SSE。保存草稿会重置调试通过标记，发布前需调试通过。

安全更新后，代码节点默认禁用宿主执行，仅允许管理员配置的一次性隔离 Docker 执行器；不可用时返回业务失败。模板节点只允许变量、下标和基础过滤器，禁止调用、属性访问、循环和运算。HTTP 节点/工具以及下载接口禁止未授权内网地址及重定向，内网访问需 OUTBOUND_ALLOWED_HOSTS 精确主机白名单。

export-template 返回 {content,filename,warnings}，content 是 JSON 字符串，不是下载流，内容取当前草稿。import-template 请求：

```json
{"content":"<完整模板 JSON 文本>","name":"新工作流","tool_call_name":"imported_flow","preview":true}
```

name/tool_call_name 可省略以采用模板值；preview=true 仅校验，返回 {name,tool_call_name,node_count,edge_count,warnings}；false（默认）创建新草稿并额外返回 id，不覆盖现有工作流。实际导入会重新校验，不依赖客户端先预览。

仅接受 format=llmops-workflow、version=1.0，不直接兼容 Dify DSL。最大 1MB、200 节点、500 连线，限制嵌套深度与非有限数值。未知/重复节点、损坏连线和无效引用会拒绝。导入不执行代码或请求网络，知识库和 API/MCP 连接需重新绑定，常见凭据/HTTP 常量会清理；代码和提示词里的任意秘密仍需分享前人工检查。

## SSE 流式协议

对话调试、辅助 Agent、WebApp 聊天、开放 API 流模式、提示词优化、工作流调试、文字转语音返回 text/event-stream。使用支持 POST、Body 与 Authorization 的流式 fetch/curl；原生 EventSource 不能直接用于这些 POST 接口。

空行分隔事件。网络 chunk 不等于事件边界，需缓存后切分 event/data。响应前也可能返回普通 JSON 错误，应检查 Content-Type；HTTP 200 不代表流内无错误。

```text
event: agent_message
data: {"event":"agent_message","id":"<event_uuid>","conversation_id":"<uuid>","message_id":"<uuid>","task_id":"<uuid>","answer":"你好"}

```

示例已省略其他字段。Agent 事件含 thought/observation/tool/tool_input/latency，调试流还可有 token/费用统计。id 是事件 ID，message_id 是消息 ID；同一事件可能多次产生增量，文本应按 ID 累加。

| 场景 | 事件 / data |
| --- | --- |
| Agent | long_term_memory_recall、agent_thought、agent_message、agent_action、dataset_retrieval、agent_end、stop、error、timeout、ping；定义见 [queue_entity.py](internal/core/agent/entities/queue_entity.py) |
| 提示词优化 | optimize_prompt，{optimize_prompt:"增量文本"} |
| 工作流 | workflow，含 id,node_data,status,inputs,outputs,latency,error |
| 文字转语音 | tts_message，含 conversation_id,message_id,audio,format；audio 为 Base64，Realtime 默认 pcm16、sample_rate=24000；旧 Speech 模式 mp3 |
| 语音结束/错误 | tts_end 或 error；后者含 message，不能当作音频 |

停止生成使用流中 task_id 调用对应 stop 路由；提交停止信号后仍应处理剩余事件/连接关闭。

```bash
curl -N -X POST 'http://127.0.0.1:5001/assistant-agent/chat' \
  -H 'Authorization: Bearer <access_token>' -H 'Content-Type: application/json' \
  -d '{"query":"介绍一下平台","image_urls":[]}'
```

## 开放 API 与 WebApp

`/openapi/chat` 的 Bearer 使用 `/openapi/api-keys` 创建的 API Key，**不是登录 JWT**。应用须属于 Key 对应工作区且已发布；X-Workspace-Id 不会给 Key 额外权限。

```bash
curl -N -X POST 'http://127.0.0.1:5001/openapi/chat' \
  -H 'Authorization: Bearer <api_key>' -H 'Content-Type: application/json' \
  -d '{"app_id":"<app_uuid>","query":"你好","image_urls":[],"stream":true}'
```

app_id/query 必填；image_urls 最多 5 个 URL；stream 默认 true。首次可省略 end_user_id/conversation_id，续聊同时传上次返回的两个 UUID。stream=false 返回 data 含 id,end_user_id,conversation_id,query,image_urls,answer,total_token_count,latency,agent_thoughts；当前块响应 total_token_count 固定 0，不能用作实际计费。

WebApp token 来自 published-config，所有 WebApp 接口当前都要求 JWT。GET 应用信息返回公开配置与模型特性，聊天请求 {query,image_urls,conversation_id} 返回 SSE。会话列表按 is_pinned 过滤，不分页。会话历史、改名、置顶和删除都校验资源归属；持有 UUID 不代表有权访问。

## 分析与平台回调

GET `/analysis/{app_id}` 按天缓存最近 7 个完整日的统计及相邻 7 日环比。total_messages,active_accounts,avg_of_conversation_messages,token_output_rate,cost_consumption 为 {data,pop}；total_messages_trend,active_accounts_trend,avg_of_conversation_messages_trend,cost_consumption_trend 为 {x_axis,y_axis}。费用依据本地价格配置，不是供应商最终账单。

`/platform/{app_id}/wechat-config` 管理微信配置，字段 wechat_app_id/wechat_app_secret/wechat_token；GET 含敏感字段，避免日志记录。`/wechat/{app_id}` 是微信回调：GET 接收 signature,timestamp,nonce,echostr；POST 接收微信 XML，返回微信协议内容，不遵循统一 JSON 格式。

## 故障排查

| 现象 | 检查项 |
| --- | --- |
| HTTP 200 但操作失败 | JSON code 与 message |
| 未授权 | JWT 过期、Bearer 错误、开放 API 误用 JWT |
| forbidden | 成员关系、角色、工作区 ID 和资源归属 |
| 500 | 后台堆栈、数据库连接/迁移、代码异常；前端通用消息不包含具体原因 |
| 文档停在 waiting | worker、Redis、对象存储、Embedding、Weaviate |
| 无法解密供应商/MCP | API 与 worker 的对应加密密钥是否一致 |
| 内网服务被拒 | 对应白名单，容器内 localhost 的实际含义 |
| SSE 已开始仍报错 | 流内错误、上游协议、模型权限、工具执行和中断 |
| health 成功但业务失败 | health 仅表示 HTTP 进程存活，不验证 DB/Redis/模型 |

部署与启动见 [项目 README](../README.md)，模板功能取舍见 [适配评估](../docs/dify-feature-review.md)。以下字段表为声明式 Schema；手写供应商、MCP、草稿图配置规则以前文为准。





## 完整路由目录

路径中的 `<uuid:名称>` 为 UUID 路径参数，`<string:名称>` 为字符串；实际请求不包含尖括号或类型前缀。Query 放在 URL，JSON 放在 Body，未列额外字段的操作只需路径参数及凭据。表中 JWT 还受前述工作区角色与资源归属约束；写操作通常不允许 viewer。响应列描述统一外壳内的 data，SSE/二进制除外。

`GET /health`：公开，返回 `{status:"ok"}`，仅探测 HTTP 进程存活。


### AI 应用

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| GET | `/ping` | 登录状态探测 | JWT | — | {pong}；[实现](internal/handler/app_handler.py#L231) |
| GET | `/apps` | 获取当前登录账号的应用分页列表数据 | JWT | Query：[GetAppsWithPageReq](#getappswithpagereq) | 分页：[GetAppsWithPageResp](#getappswithpageresp)；[实现](internal/handler/app_handler.py#L85) |
| POST | `/apps` | 调用服务创建新的APP记录 | JWT | JSON：[CreateAppReq](#createappreq) | {id}；[实现](internal/handler/app_handler.py#L39) |
| GET | `/apps/<uuid:app_id>` | 获取指定的应用基础信息 | JWT | — | [GetAppResp](#getappresp)；[实现](internal/handler/app_handler.py#L53) |
| POST | `/apps/<uuid:app_id>` | 根据传递的信息更新指定的应用 | JWT | JSON：[UpdateAppReq](#updateappreq) | 成功消息，data={}；[实现](internal/handler/app_handler.py#L60) |
| POST | `/apps/<uuid:app_id>/delete` | 根据传递的信息删除指定的应用 | JWT | — | 成功消息，data={}；[实现](internal/handler/app_handler.py#L79) |
| POST | `/apps/<uuid:app_id>/copy` | 根据传递的应用id快速拷贝该应用 | JWT | — | {id}；[实现](internal/handler/app_handler.py#L73) |
| GET | `/apps/<uuid:app_id>/draft-app-config` | 根据传递的应用id获取应用的最新草稿配置 | JWT | — | 应用草稿配置对象；[实现](internal/handler/app_handler.py#L101) |
| POST | `/apps/<uuid:app_id>/draft-app-config` | 根据传递的应用id+草稿配置更新应用的最新草稿配置 | JWT | JSON：应用草稿的部分字段 | 成功消息；[实现](internal/handler/app_handler.py#L107) |
| POST | `/apps/<uuid:app_id>/publish` | 根据传递的应用id发布/更新特定的草稿配置信息 | JWT | — | 成功消息，data={}；[实现](internal/handler/app_handler.py#L118) |
| POST | `/apps/<uuid:app_id>/cancel-publish` | 根据传递的应用id，取消发布指定的应用配置信息 | JWT | — | 成功消息，data={}；[实现](internal/handler/app_handler.py#L124) |
| GET | `/apps/<uuid:app_id>/publish-histories` | 根据传递的应用id，获取应用发布历史列表 | JWT | Query：[GetPublishHistoriesWithPageReq](#getpublishhistorieswithpagereq) | 分页：[GetPublishHistoriesWithPageResp](#getpublishhistorieswithpageresp)；[实现](internal/handler/app_handler.py#L143) |
| POST | `/apps/<uuid:app_id>/fallback-history` | 根据传递的应用id+历史配置版本id，退回指定版本到草稿中 | JWT | JSON：[FallbackHistoryToDraftReq](#fallbackhistorytodraftreq) | 成功消息，data={}；[实现](internal/handler/app_handler.py#L130) |
| GET | `/apps/<uuid:app_id>/summary` | 根据传递的应用id获取调试会话长期记忆 | JWT | — | {summary}；[实现](internal/handler/app_handler.py#L159) |
| POST | `/apps/<uuid:app_id>/summary` | 根据传递的应用id+摘要信息更新调试会话长期记忆 | JWT | JSON：[UpdateDebugConversationSummaryReq](#updatedebugconversationsummaryreq) | 成功消息，data={}；[实现](internal/handler/app_handler.py#L165) |
| POST | `/apps/<uuid:app_id>/conversations/delete-debug-conversation` | 根据传递的应用id，清空该应用的调试会话记录 | JWT | — | 成功消息，data={}；[实现](internal/handler/app_handler.py#L178) |
| POST | `/apps/<uuid:app_id>/conversations` | 根据传递的应用id+query，发起调试对话 | JWT | JSON：[DebugChatReq](#debugchatreq) | SSE；[实现](internal/handler/app_handler.py#L184) |
| POST | `/apps/<uuid:app_id>/conversations/tasks/<uuid:task_id>/stop` | 根据传递的应用id+任务id停止某个应用的指定调试会话 | JWT | — | 成功消息，data={}；[实现](internal/handler/app_handler.py#L197) |
| GET | `/apps/<uuid:app_id>/conversations/messages` | 根据传递的应用id，获取该应用的调试会话分页列表记录 | JWT | Query：[GetDebugConversationMessagesWithPageReq](#getdebugconversationmessageswithpagereq) | 分页：[GetDebugConversationMessagesWithPageResp](#getdebugconversationmessageswithpageresp)；[实现](internal/handler/app_handler.py#L203) |
| GET | `/apps/<uuid:app_id>/published-config` | 根据传递的应用id获取应用的发布配置信息 | JWT | — | {web_app:{token,status}}；[实现](internal/handler/app_handler.py#L219) |
| POST | `/apps/<uuid:app_id>/published-config/regenerate-web-app-token` | 根据传递的应用id重新生成WebApp凭证标识 | JWT | — | {token}；[实现](internal/handler/app_handler.py#L225) |

### 内置工具

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| GET | `/builtin-tools` | 获取LLMOps所有内置工具信息+提供商信息 | JWT | — | 工具提供者数组，含 tools；[实现](internal/handler/builtin_tool_handler.py#L21) |
| GET | `/builtin-tools/<string:provider_name>/tools/<string:tool_name>` | 根据传递的提供商名字+工具名字获取指定工具的信息 | JWT | — | 工具详情，含 provider/inputs/params；[实现](internal/handler/builtin_tool_handler.py#L27) |
| GET | `/builtin-tools/<string:provider_name>/icon` | 根据传递的提供商获取icon图标流信息 | 公开 | — | 图片二进制（SVG 为 image/svg+xml）；[实现](internal/handler/builtin_tool_handler.py#L32) |
| GET | `/builtin-tools/categories` | 获取所有内置提供商的分类信息 | JWT | — | 分类数组：category/name/icon；[实现](internal/handler/builtin_tool_handler.py#L38) |

### 自定义 API 工具

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| GET | `/api-tools` | 获取API工具提供者列表信息，该接口支持分页 | JWT | Query：[GetApiToolProvidersWithPageReq](#getapitoolproviderswithpagereq) | 分页：[GetApiToolProvidersWithPageResp](#getapitoolproviderswithpageresp)；[实现](internal/handler/api_tool_handler.py#L31) |
| POST | `/api-tools/validate-openapi-schema` | 校验传递的openapi_schema字符串是否正确 | JWT；owner/admin | JSON：[ValidateOpenAPISchemaReq](#validateopenapischemareq) | 成功消息，data={}；[实现](internal/handler/api_tool_handler.py#L94) |
| POST | `/api-tools` | 创建自定义API工具 | JWT；owner/admin | JSON：[CreateApiToolReq](#createapitoolreq) | 成功消息，data={}；[实现](internal/handler/api_tool_handler.py#L47) |
| GET | `/api-tools/<uuid:provider_id>` | 根据传递的provider_id获取工具提供者的原始信息 | JWT；owner/admin | — | [GetApiToolProviderResp](#getapitoolproviderresp)；[实现](internal/handler/api_tool_handler.py#L78) |
| POST | `/api-tools/<uuid:provider_id>` | 更新自定义API工具提供者信息 | JWT；owner/admin | JSON：[UpdateApiToolProviderReq](#updateapitoolproviderreq) | 成功消息，data={}；[实现](internal/handler/api_tool_handler.py#L58) |
| GET | `/api-tools/<uuid:provider_id>/tools/<string:tool_name>` | 根据传递的provider_id+tool_name获取工具的详情信息 | JWT | — | [GetApiToolResp](#getapitoolresp)；[实现](internal/handler/api_tool_handler.py#L69) |
| POST | `/api-tools/<uuid:provider_id>/delete` | 根据传递的provider_id删除对应的工具提供者信息 | JWT；owner/admin | — | 成功消息，data={}；[实现](internal/handler/api_tool_handler.py#L87) |

### 文件上传

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| POST | `/upload-files/file` | 上传文件/文档 | JWT | multipart：[UploadFileReq](#uploadfilereq) | [UploadFileResp](#uploadfileresp)；[实现](internal/handler/upload_file_handler.py#L20) |
| POST | `/upload-files/image` | 上传图片 | JWT | multipart：[UploadImageReq](#uploadimagereq) | {image_url}；[实现](internal/handler/upload_file_handler.py#L35) |

### 知识库

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| GET | `/datasets` | 获取知识库分页+搜索列表数据 | JWT | Query：[GetDatasetsWithPageReq](#getdatasetswithpagereq) | 分页：[GetDatasetsWithPageResp](#getdatasetswithpageresp)；[实现](internal/handler/dataset_handler.py#L105) |
| POST | `/datasets` | 创建知识库 | JWT | JSON：[CreateDatasetReq](#createdatasetreq) | 成功消息，data={}；[实现](internal/handler/dataset_handler.py#L63) |
| GET | `/datasets/<uuid:dataset_id>` | 根据传递的知识库id获取详情 | JWT | — | [GetDatasetResp](#getdatasetresp)；[实现](internal/handler/dataset_handler.py#L77) |
| POST | `/datasets/<uuid:dataset_id>` | 根据传递的知识库id+信息更新知识库 | JWT | JSON：[UpdateDatasetReq](#updatedatasetreq) | 成功消息，data={}；[实现](internal/handler/dataset_handler.py#L85) |
| GET | `/datasets/<uuid:dataset_id>/queries` | 根据传递的知识库id获取最近的10条查询记录 | JWT | — | 数组：[GetDatasetQueriesResp](#getdatasetqueriesresp)；[实现](internal/handler/dataset_handler.py#L56) |
| POST | `/datasets/<uuid:dataset_id>/delete` | 根据传递的知识库id删除知识库 | JWT | — | 成功消息，data={}；[实现](internal/handler/dataset_handler.py#L99) |
| POST | `/datasets/<uuid:dataset_id>/hit` | 根据传递的知识库id+检索参数执行召回测试 | JWT | JSON：[HitReq](#hitreq) | 命中片段数组，含 document/score；[实现](internal/handler/dataset_handler.py#L43) |

### 知识库文档

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| GET | `/datasets/<uuid:dataset_id>/documents` | 根据传递的知识库id获取文档分页列表数据 | JWT | Query：[GetDocumentsWithPageReq](#getdocumentswithpagereq) | 分页：[GetDocumentsWithPageResp](#getdocumentswithpageresp)；[实现](internal/handler/document_handler.py#L89) |
| POST | `/datasets/<uuid:dataset_id>/documents` | 知识库新增/上传文档列表 | JWT | JSON：[CreateDocumentsReq](#createdocumentsreq) | [CreateDocumentsResp](#createdocumentsresp)；[实现](internal/handler/document_handler.py#L31) |
| GET | `/datasets/<uuid:dataset_id>/documents/<uuid:document_id>` | 根据传递的知识库id+文档id获取文档详情信息 | JWT | — | [GetDocumentResp](#getdocumentresp)；[实现](internal/handler/document_handler.py#L47) |
| POST | `/datasets/<uuid:dataset_id>/documents/<uuid:document_id>/name` | 根据传递的知识库id+文档id更新对应文档的名称信息 | JWT | JSON：[UpdateDocumentNameReq](#updatedocumentnamereq) | 成功消息，data={}；[实现](internal/handler/document_handler.py#L56) |
| POST | `/datasets/<uuid:dataset_id>/documents/<uuid:document_id>/enabled` | 根据传递的知识库id+文档id更新指定文档的启用状态 | JWT | JSON：[UpdateDocumentEnabledReq](#updatedocumentenabledreq) | 成功消息，data={}；[实现](internal/handler/document_handler.py#L69) |
| POST | `/datasets/<uuid:dataset_id>/documents/<uuid:document_id>/delete` | 根据传递的知识库id+文档id删除指定的文档信息 | JWT | — | 成功消息，data={}；[实现](internal/handler/document_handler.py#L82) |
| GET | `/datasets/<uuid:dataset_id>/documents/batch/<string:batch>` | 根据传递的知识库id+批处理标识获取文档的状态 | JWT | — | JSON data；[实现](internal/handler/document_handler.py#L105) |

### 文档片段

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| GET | `/datasets/<uuid:dataset_id>/documents/<uuid:document_id>/segments` | 获取指定知识库文档的片段列表信息 | JWT | Query：[GetSegmentsWithPageReq](#getsegmentswithpagereq) | 分页：[GetSegmentsWithPageResp](#getsegmentswithpageresp)；[实现](internal/handler/segment_handler.py#L43) |
| POST | `/datasets/<uuid:dataset_id>/documents/<uuid:document_id>/segments` | 根据传递的信息创建知识库文档片段 | JWT | JSON：[CreateSegmentReq](#createsegmentreq) | 成功消息，data={}；[实现](internal/handler/segment_handler.py#L30) |
| GET | `/datasets/<uuid:dataset_id>/documents/<uuid:document_id>/segments/<uuid:segment_id>` | 获取指定的文档片段信息详情 | JWT | — | [GetSegmentResp](#getsegmentresp)；[实现](internal/handler/segment_handler.py#L59) |
| POST | `/datasets/<uuid:dataset_id>/documents/<uuid:document_id>/segments/<uuid:segment_id>` | 根据传递的信息更新文档片段信息 | JWT | JSON：[UpdateSegmentReq](#updatesegmentreq) | 成功消息，data={}；[实现](internal/handler/segment_handler.py#L85) |
| POST | `/datasets/<uuid:dataset_id>/documents/<uuid:document_id>/segments/<uuid:segment_id>/enabled` | 根据传递的信息更新指定的文档片段启用状态 | JWT | JSON：[UpdateSegmentEnabledReq](#updatesegmentenabledreq) | 成功消息，data={}；[实现](internal/handler/segment_handler.py#L66) |
| POST | `/datasets/<uuid:dataset_id>/documents/<uuid:document_id>/segments/<uuid:segment_id>/delete` | 根据传递的信息删除指定的文档片段信息 | JWT | — | 成功消息，data={}；[实现](internal/handler/segment_handler.py#L79) |

### OAuth

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| GET | `/oauth/<string:provider_name>` | 根据传递的提供商名字获取授权认证重定向地址 | 公开 | — | {redirect_url}；[实现](internal/handler/oauth_handler.py#L24) |
| POST | `/oauth/authorize/<string:provider_name>` | 根据传递的提供商名字+code获取第三方授权信息 | 公开 | JSON：[AuthorizeReq](#authorizereq) | [AuthorizeResp](#authorizeresp)；[实现](internal/handler/oauth_handler.py#L35) |

### 登录与退出

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| POST | `/auth/password-login` | 账号密码登录 | 公开 | JSON：[PasswordLoginReq](#passwordloginreq) | [PasswordLoginResp](#passwordloginresp)；[实现](internal/handler/auth_handler.py#L21) |
| POST | `/auth/logout` | 撤销当前 JWT 会话并退出登录 | JWT | — | 成功消息，data={}；[实现](internal/handler/auth_handler.py#L37) |

### 个人账号

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| GET | `/account` | 获取当前登录账号信息 | JWT | — | [GetCurrentUserResp](#getcurrentuserresp)；[实现](internal/handler/account_handler.py#L20) |
| POST | `/account/password` | 更新当前登录账号密码 | JWT | JSON：[UpdatePasswordReq](#updatepasswordreq) | 成功消息，data={}；[实现](internal/handler/account_handler.py#L26) |
| POST | `/account/name` | 更新当前登录账号名称 | JWT | JSON：[UpdateNameReq](#updatenamereq) | 成功消息，data={}；[实现](internal/handler/account_handler.py#L39) |
| POST | `/account/avatar` | 更新当前账号头像信息 | JWT | JSON：[UpdateAvatarReq](#updateavatarreq) | 成功消息，data={}；[实现](internal/handler/account_handler.py#L52) |

### AI 辅助

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| POST | `/ai/optimize-prompt` | 根据传递的预设prompt进行优化 | JWT | JSON：[OptimizePromptReq](#optimizepromptreq) | SSE optimize_prompt；[实现](internal/handler/ai_handler.py#L20) |
| POST | `/ai/suggested-questions` | 根据传递的消息id生成建议问题列表 | JWT | JSON：[GenerateSuggestedQuestionsReq](#generatesuggestedquestionsreq) | 建议问题字符串数组；[实现](internal/handler/ai_handler.py#L33) |

### 开放 API 密钥管理

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| GET | `/openapi/api-keys` | 获取当前登录账号的API秘钥分页列表信息 | JWT；owner/admin | — | 分页：[GetApiKeysWithPageResp](#getapikeyswithpageresp)；[实现](internal/handler/api_key_handler.py#L74) |
| POST | `/openapi/api-keys` | 创建API秘钥 | JWT；owner/admin | JSON：[CreateApiKeyReq](#createapikeyreq) | 成功消息，data={}；[实现](internal/handler/api_key_handler.py#L28) |
| POST | `/openapi/api-keys/<uuid:api_key_id>` | 根据传递的信息更新API秘钥 | JWT；owner/admin | JSON：[UpdateApiKeyReq](#updateapikeyreq) | 成功消息，data={}；[实现](internal/handler/api_key_handler.py#L47) |
| POST | `/openapi/api-keys/<uuid:api_key_id>/is-active` | 根据传递的信息更新API秘钥激活状态 | JWT；owner/admin | JSON：[UpdateApiKeyIsActiveReq](#updateapikeyisactivereq) | 成功消息，data={}；[实现](internal/handler/api_key_handler.py#L61) |
| POST | `/openapi/api-keys/<uuid:api_key_id>/delete` | 根据传递的id删除API秘钥 | JWT；owner/admin | — | 成功消息，data={}；[实现](internal/handler/api_key_handler.py#L41) |

### 开放 API 调用

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| POST | `/openapi/chat` | 开放Chat对话接口 | API Key | JSON：[OpenAPIChatReq](#openapichatreq) | SSE 或块响应（由 stream 决定）；[实现](internal/handler/openapi_handler.py#L20) |

### 内置应用广场

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| GET | `/builtin-apps/categories` | 获取内置应用分类列表信息 | JWT | — | 数组：[GetBuiltinAppCategoriesResp](#getbuiltinappcategoriesresp)；[实现](internal/handler/builtin_app_handler.py#L24) |
| GET | `/builtin-apps` | 获取所有内置应用列表信息 | JWT | — | 数组：[GetBuiltinAppsResp](#getbuiltinappsresp)；[实现](internal/handler/builtin_app_handler.py#L31) |
| POST | `/builtin-apps/add-builtin-app-to-space` | 将指定的内置应用添加到个人空间 | JWT | JSON：[AddBuiltinAppToSpaceReq](#addbuiltinapptospacereq) | {id}；[实现](internal/handler/builtin_app_handler.py#L38) |

### 工作流

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| GET | `/workflows` | 获取当前登录账号下的工作流分页列表数据 | JWT | Query：[GetWorkflowsWithPageReq](#getworkflowswithpagereq) | 分页：[GetWorkflowsWithPageResp](#getworkflowswithpageresp)；[实现](internal/handler/workflow_handler.py#L82) |
| POST | `/workflows/import-template` | 校验或导入工作流模板 | JWT | JSON：content、可选 name/tool_call_name/preview | 模板预览；导入额外含 id；[实现](internal/handler/workflow_handler.py#L33) |
| GET | `/workflows/<uuid:workflow_id>/export-template` | 导出当前工作流草稿模板 | JWT | — | {content,filename,warnings}；[实现](internal/handler/workflow_handler.py#L29) |
| POST | `/workflows` | 新增工作流 | JWT | JSON：[CreateWorkflowReq](#createworkflowreq) | {id}；[实现](internal/handler/workflow_handler.py#L43) |
| GET | `/workflows/<uuid:workflow_id>` | 根据传递的工作流id获取工作流详情 | JWT | — | [GetWorkflowResp](#getworkflowresp)；[实现](internal/handler/workflow_handler.py#L75) |
| POST | `/workflows/<uuid:workflow_id>` | 根据传递的工作流id获取工作流详情 | JWT | JSON：[UpdateWorkflowReq](#updateworkflowreq) | 成功消息，data={}；[实现](internal/handler/workflow_handler.py#L62) |
| POST | `/workflows/<uuid:workflow_id>/delete` | 根据传递的工作流id删除指定的工作流 | JWT | — | 成功消息，data={}；[实现](internal/handler/workflow_handler.py#L56) |
| POST | `/workflows/<uuid:workflow_id>/draft-graph` | 根据传递的工作流id+请求信息更新工作流草稿图配置 | JWT | JSON：{nodes,edges} | 成功消息；[实现](internal/handler/workflow_handler.py#L98) |
| GET | `/workflows/<uuid:workflow_id>/draft-graph` | 根据传递的工作流id获取该工作流的草稿配置信息 | JWT | — | {nodes,edges}，含节点元数据；[实现](internal/handler/workflow_handler.py#L112) |
| POST | `/workflows/<uuid:workflow_id>/debug` | 根据传递的变量字典+工作流id调试指定的工作流 | JWT | JSON：开始节点输入对象 | SSE workflow；[实现](internal/handler/workflow_handler.py#L118) |
| POST | `/workflows/<uuid:workflow_id>/publish` | 根据传递的工作流id发布指定的工作流 | JWT | — | 成功消息，data={}；[实现](internal/handler/workflow_handler.py#L129) |
| POST | `/workflows/<uuid:workflow_id>/cancel-publish` | 根据传递的工作流id取消发布指定的工作流 | JWT | — | 成功消息，data={}；[实现](internal/handler/workflow_handler.py#L135) |

### 模型目录

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| GET | `/language-models` | 获取所有的语言模型提供商信息 | JWT | — | 供应商数组，含 models；[实现](internal/handler/language_model_handler.py#L21) |
| GET | `/language-models/<string:provider_name>/icon` | 根据传递的提供者名字获取指定提供商的icon图标 | 公开 | — | 图片二进制（SVG 为 image/svg+xml）；[实现](internal/handler/language_model_handler.py#L30) |
| GET | `/language-models/<string:provider_name>/<string:model_name>` | 根据传递的提供商名字+模型名字获取模型详细信息 | JWT | — | 模型元数据对象；[实现](internal/handler/language_model_handler.py#L26) |

### 辅助 Agent

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| POST | `/assistant-agent/chat` | 与辅助智能体进行对话聊天 | JWT | JSON：[AssistantAgentChat](#assistantagentchat) | SSE；[实现](internal/handler/assistant_agent_handler.py#L27) |
| POST | `/assistant-agent/chat/<uuid:task_id>/stop` | 停止与辅助智能体的对话聊天 | JWT | — | 成功消息，data={}；[实现](internal/handler/assistant_agent_handler.py#L40) |
| GET | `/assistant-agent/messages` | 获取与辅助智能体的消息分页列表 | JWT | Query：[GetAssistantAgentMessagesWithPageReq](#getassistantagentmessageswithpagereq) | 分页：[GetAssistantAgentMessagesWithPageResp](#getassistantagentmessageswithpageresp)；[实现](internal/handler/assistant_agent_handler.py#L46) |
| POST | `/assistant-agent/delete-conversation` | 清空/删除与辅助智能体的聊天会话记录 | JWT | — | 成功消息，data={}；[实现](internal/handler/assistant_agent_handler.py#L64) |

### 应用分析

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| GET | `/analysis/<uuid:app_id>` | 根据传递的应用id获取应用的统计信息 | JWT | — | 概览、环比和趋势对象；[实现](internal/handler/analysis_handler.py#L20) |

### WebApp

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| GET | `/web-apps/<string:token>` | 根据传递的token凭证标识获取WebApp基础信息 | JWT | — | WebApp 配置、模型特性；[实现](internal/handler/web_app_handler.py#L26) |
| POST | `/web-apps/<string:token>/chat` | 根据传递的token+query等信息与WebApp进行对话 | JWT | JSON：[WebAppChatReq](#webappchatreq) | SSE；[实现](internal/handler/web_app_handler.py#L35) |
| POST | `/web-apps/<string:token>/chat/<uuid:task_id>/stop` | 根据传递的token+task_id停止与WebApp的对话 | JWT | — | 成功消息，data={}；[实现](internal/handler/web_app_handler.py#L48) |
| GET | `/web-apps/<string:token>/conversations` | 根据传递的token+is_pinned获取指定WebApp下的所有会话列表信息 | JWT | Query：[GetConversationsReq](#getconversationsreq) | 数组：[GetConversationsResp](#getconversationsresp)；[实现](internal/handler/web_app_handler.py#L54) |

### 会话管理

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| GET | `/conversations/<uuid:conversation_id>/messages` | 根据传递的会话id获取该会话的消息列表分页数据 | JWT | Query：[GetConversationMessagesWithPageReq](#getconversationmessageswithpagereq) | 分页：[GetConversationMessagesWithPageResp](#getconversationmessageswithpageresp)；[实现](internal/handler/conversation_handler.py#L28) |
| POST | `/conversations/<uuid:conversation_id>/delete` | 根据传递的会话id删除指定的会话 | JWT | — | 成功消息，data={}；[实现](internal/handler/conversation_handler.py#L48) |
| POST | `/conversations/<uuid:conversation_id>/messages/<uuid:message_id>/delete` | 根据传递的会话id+消息id删除指定的消息 | JWT | — | 成功消息，data={}；[实现](internal/handler/conversation_handler.py#L55) |
| GET | `/conversations/<uuid:conversation_id>/name` | 根据传递的会话id获取指定会话的名字 | JWT | — | {name}；[实现](internal/handler/conversation_handler.py#L62) |
| POST | `/conversations/<uuid:conversation_id>/name` | 根据传递的会话id+name更新会话名字 | JWT | JSON：[UpdateConversationNameReq](#updateconversationnamereq) | 成功消息，data={}；[实现](internal/handler/conversation_handler.py#L71) |
| POST | `/conversations/<uuid:conversation_id>/is-pinned` | 根据传递的会话id+is_pinned更新会话的置顶状态 | JWT | JSON：[UpdateConversationIsPinnedReq](#updateconversationispinnedreq) | 成功消息，data={}；[实现](internal/handler/conversation_handler.py#L84) |

### 语音

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| POST | `/audio/audio-to-text` | 将语音转换成文本 | JWT | multipart：[AudioToTextReq](#audiototextreq) | {text}；[实现](internal/handler/audio_handler.py#L20) |
| POST | `/audio/message-to-audio` | 将消息转换成流式输出音频 | JWT | JSON：[MessageToAudioReq](#messagetoaudioreq) | SSE tts_message/tts_end/error；[实现](internal/handler/audio_handler.py#L33) |

### 微信配置

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| GET | `/platform/<uuid:app_id>/wechat-config` | 根据传递的id获取指定应用的微信配置 | JWT；owner/admin | — | [GetWechatConfigResp](#getwechatconfigresp)；[实现](internal/handler/platform_handler.py#L21) |
| POST | `/platform/<uuid:app_id>/wechat-config` | 根据传递的应用id更新该应用的微信发布配置 | JWT；owner/admin | JSON：[UpdateWechatConfigReq](#updatewechatconfigreq) | 成功消息，data={}；[实现](internal/handler/platform_handler.py#L32) |

### 微信回调

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| GET | `/wechat/<uuid:app_id>` | Agent微信API校验与消息推送 | 微信签名 | GET：签名参数；POST：微信 XML | 微信协议响应；[实现](internal/handler/wechat_handler.py#L17) |
| POST | `/wechat/<uuid:app_id>` | Agent微信API校验与消息推送 | 微信签名 | GET：签名参数；POST：微信 XML | 微信协议响应；[实现](internal/handler/wechat_handler.py#L17) |

### 工作区设置

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| GET | `/settings/workspaces` | 获取可访问工作区 | JWT | — | 工作区数组；[实现](internal/handler/settings_handler.py#L22) |
| GET | `/settings/members` | 读取工作区成员 | JWT | — | 成员结构；[实现](internal/handler/settings_handler.py#L26) |
| POST | `/settings/members` | 添加成员或修改角色 | JWT；owner/admin | JSON：email、role | 成员结构；[实现](internal/handler/settings_handler.py#L30) |
| POST | `/settings/members/remove` | 移除成员 | JWT；owner/admin | JSON：email | 成员结构；[实现](internal/handler/settings_handler.py#L35) |
| GET | `/settings/providers` | 读取供应商配置状态 | JWT | — | 供应商列表结构；[实现](internal/handler/settings_handler.py#L40) |
| POST | `/settings/providers/<string:provider>` | 保存供应商配置 | JWT；owner/admin | JSON：见供应商配置字段 | 供应商列表结构；[实现](internal/handler/settings_handler.py#L44) |
| POST | `/settings/providers/<string:provider>/test` | 测试供应商连接并读取模型 | JWT；owner/admin | JSON：见供应商配置字段 | {models}；[实现](internal/handler/settings_handler.py#L49) |
| POST | `/settings/providers/<string:provider>/delete` | 删除供应商配置 | JWT；owner/admin | — | 供应商列表结构；[实现](internal/handler/settings_handler.py#L54) |

### MCP 服务

| 方法 | 路径 | 用途 | 鉴权 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| GET | `/mcp-servers` | 列出 MCP 服务 | JWT；owner/admin | — | MCP 服务数组；[实现](internal/handler/mcp_handler.py#L41) |
| POST | `/mcp-servers` | 创建 MCP 服务并发现工具 | JWT；owner/admin | JSON：MCP 保存字段 | MCP 服务对象；[实现](internal/handler/mcp_handler.py#L45) |
| POST | `/mcp-servers/test` | 测试 MCP 连接 | JWT；owner/admin | JSON：MCP 连接字段、可选 id | {tool_count,tools}；[实现](internal/handler/mcp_handler.py#L50) |
| POST | `/mcp-servers/<uuid:provider_id>` | 更新 MCP 服务并发现工具 | JWT；owner/admin | JSON：MCP 保存字段 | MCP 服务对象；[实现](internal/handler/mcp_handler.py#L55) |
| POST | `/mcp-servers/<uuid:provider_id>/sync` | 重新同步 MCP 工具 | JWT；owner/admin | — | MCP 服务对象；[实现](internal/handler/mcp_handler.py#L60) |
| POST | `/mcp-servers/<uuid:provider_id>/toggle` | 启用或停用 MCP 服务 | JWT；owner/admin | JSON：enabled | MCP 服务对象；[实现](internal/handler/mcp_handler.py#L64) |
| POST | `/mcp-servers/<uuid:provider_id>/delete` | 删除 MCP 服务 | JWT；owner/admin | — | null；[实现](internal/handler/mcp_handler.py#L69) |

## 请求字段参考

以下类名对应路由目录中的请求结构。分页类继承的 current_page/page_size 使用公共约定；标注自定义校验的字段还需满足相应模块规则。默认值为服务端 Schema 声明值，不能据此推断所有字段都可省略。ListField/DictField 必须按数组/对象提交。


### UpdatePasswordReq

更新账号密码请求。来源：[Schema](internal/schema/account_schema.py#L36)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| password | string | 必填；正则校验，见 Schema |

### UpdateNameReq

更新账号名称请求。来源：[Schema](internal/schema/account_schema.py#L44)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| name | string | 必填；Length(min=3, max=30) |

### UpdateAvatarReq

更新账号头像请求。来源：[Schema](internal/schema/account_schema.py#L52)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| avatar | string | 必填；URL |

### GenerateSuggestedQuestionsReq

生成建议问题列表请求结构体。来源：[Schema](internal/schema/ai_schema.py#L8)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| message_id | string | 必填；UUID |

### OptimizePromptReq

优化预设prompt请求结构体。来源：[Schema](internal/schema/ai_schema.py#L16)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| prompt | string | 必填；Length(max=2000) |

### CreateApiKeyReq

创建API秘钥请求。来源：[Schema](internal/schema/api_key_schema.py#L12)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| is_active | boolean | 未声明默认值；见模块规则 |
| remark | string | Length(max=100) |

### UpdateApiKeyReq

更新API秘钥请求。来源：[Schema](internal/schema/api_key_schema.py#L20)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| is_active | boolean | 未声明默认值；见模块规则 |
| remark | string | Length(max=100) |

### UpdateApiKeyIsActiveReq

更新API秘钥激活请求。来源：[Schema](internal/schema/api_key_schema.py#L28)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| is_active | boolean | 未声明默认值；见模块规则 |

### ValidateOpenAPISchemaReq

校验OpenAPI规范字符串请求。来源：[Schema](internal/schema/api_tool_schema.py#L14)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| openapi_schema | string | 必填 |

### GetApiToolProvidersWithPageReq

获取API工具提供者分页列表请求。来源：[Schema](internal/schema/api_tool_schema.py#L21)。

另含公共分页参数 current_page、page_size。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| category | string | 默认 `"all"` |
| search_word | string | 可省略 |

### CreateApiToolReq

创建自定义API工具请求。来源：[Schema](internal/schema/api_tool_schema.py#L29)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| name | string | 必填；Length(min=1, max=30) |
| icon | string | 必填；URL |
| openapi_schema | string | 必填 |
| headers | array | 默认 `[]`；另有自定义字段校验 |

### UpdateApiToolProviderReq

更新API工具提供者请求。来源：[Schema](internal/schema/api_tool_schema.py#L54)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| name | string | 必填；Length(min=1, max=30) |
| icon | string | 必填；URL |
| openapi_schema | string | 必填 |
| headers | array | 默认 `[]`；另有自定义字段校验 |

### CreateAppReq

创建Agent应用请求结构体。来源：[Schema](internal/schema/app_schema.py#L18)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| name | string | 必填；Length(max=40) |
| icon | string | 必填；URL |
| description | string | Length(max=800) |

### UpdateAppReq

更新Agent应用请求结构体。来源：[Schema](internal/schema/app_schema.py#L33)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| name | string | 必填；Length(max=40) |
| icon | string | 必填；URL |
| description | string | Length(max=800) |

### GetAppsWithPageReq

获取应用分页列表数据请求。来源：[Schema](internal/schema/app_schema.py#L48)。

另含公共分页参数 current_page、page_size。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| search_word | string | 默认 `""`；可省略 |

### GetPublishHistoriesWithPageReq

获取应用发布历史配置分页列表请求。来源：[Schema](internal/schema/app_schema.py#L111)。

另含公共分页参数 current_page、page_size。

无额外字段。


### FallbackHistoryToDraftReq

回退历史版本到草稿请求结构体。来源：[Schema](internal/schema/app_schema.py#L131)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| app_config_version_id | string | 必填；另有自定义字段校验 |

### UpdateDebugConversationSummaryReq

更新应用调试会话长期记忆请求体。来源：[Schema](internal/schema/app_schema.py#L145)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| summary | string | 默认 `""` |

### DebugChatReq

应用调试会话请求结构体。来源：[Schema](internal/schema/app_schema.py#L150)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| image_urls | array | 默认 `[]`；另有自定义字段校验 |
| query | string | 必填 |

### GetDebugConversationMessagesWithPageReq

获取调试会话消息列表分页请求结构体。来源：[Schema](internal/schema/app_schema.py#L174)。

另含公共分页参数 current_page、page_size。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| created_at | integer | 默认 `0`；可省略；NumberRange(min=0) |

### AssistantAgentChat

辅助Agent会话请求结构体。来源：[Schema](internal/schema/assistant_agent_schema.py#L16)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| image_urls | array | 默认 `[]`；另有自定义字段校验 |
| query | string | 必填 |

### GetAssistantAgentMessagesWithPageReq

获取辅助智能体消息列表分页请求。来源：[Schema](internal/schema/assistant_agent_schema.py#L40)。

另含公共分页参数 current_page、page_size。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| created_at | integer | 默认 `0`；可省略；NumberRange(min=0) |

### AudioToTextReq

语音转文本请求结构。来源：[Schema](internal/schema/audio_schema.py#L9)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| file | file | 必填；FileSize(max_size=25 * 1024 * 1024)；FileAllowed(["webm", "wav"]) |

### MessageToAudioReq

消息转流式事件语音请求结构。来源：[Schema](internal/schema/audio_schema.py#L18)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| message_id | string | 必填 |

### PasswordLoginReq

账号密码登录请求结构。来源：[Schema](internal/schema/auth_schema.py#L11)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| email | string | 必填；Email；Length(min=5, max=254) |
| password | string | 必填；正则校验，见 Schema |

### AddBuiltinAppToSpaceReq

添加内置应用到个人空间请求。来源：[Schema](internal/schema/builtin_app_schema.py#L46)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| builtin_app_id | string | 默认 `""`；必填；UUID |

### GetConversationMessagesWithPageReq

获取指定会话消息列表分页数据请求结构。来源：[Schema](internal/schema/conversation_schema.py#L13)。

另含公共分页参数 current_page、page_size。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| created_at | integer | 默认 `0`；可省略；NumberRange(min=0) |

### UpdateConversationNameReq

更新会话名字请求结构体。来源：[Schema](internal/schema/conversation_schema.py#L58)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| name | string | 必填；Length(max=100) |

### UpdateConversationIsPinnedReq

更新会话置顶选项请求请求结构体。来源：[Schema](internal/schema/conversation_schema.py#L66)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| is_pinned | boolean | 默认 `false` |

### CreateDatasetReq

创建知识库请求。来源：[Schema](internal/schema/dataset_schema.py#L20)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| name | string | 必填；Length(max=100) |
| icon | string | 必填；URL |
| description | string | 默认 `""`；可省略；Length(max=2000) |

### UpdateDatasetReq

更新知识库请求。来源：[Schema](internal/schema/dataset_schema.py#L65)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| name | string | 必填；Length(max=100) |
| icon | string | 必填；URL |
| description | string | 默认 `""`；可省略；Length(max=2000) |

### GetDatasetsWithPageReq

获取知识库分页列表请求数据。来源：[Schema](internal/schema/dataset_schema.py#L81)。

另含公共分页参数 current_page、page_size。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| search_word | string | 默认 `""`；可省略 |

### HitReq

知识库召回测试请求。来源：[Schema](internal/schema/dataset_schema.py#L115)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| query | string | 必填；Length(max=200) |
| retrieval_strategy | string | 必填；AnyOf([item.value for item in RetrievalStrategy]) |
| k | integer | 必填；NumberRange(min=1, max=10) |
| score | number | NumberRange(min=0, max=0.99) |

### CreateDocumentsReq

创建/新增文档列表请求。来源：[Schema](internal/schema/document_schema.py#L17)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| upload_file_ids | array | 另有自定义字段校验 |
| process_type | string | 必填；AnyOf([ProcessType.AUTOMATIC, ProcessType.CUSTOM]) |
| rule | object | 另有自定义字段校验 |

### UpdateDocumentNameReq

更新文档名称/基础信息请求。来源：[Schema](internal/schema/document_schema.py#L179)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| name | string | 必填；Length(max=100) |

### GetDocumentsWithPageReq

获取文档分页列表请求。来源：[Schema](internal/schema/document_schema.py#L187)。

另含公共分页参数 current_page、page_size。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| search_word | string | 默认 `""`；可省略 |

### UpdateDocumentEnabledReq

更新文档启用状态请求。来源：[Schema](internal/schema/document_schema.py#L225)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| enabled | boolean | 另有自定义字段校验 |

### AuthorizeReq

第三方授权认证请求体。来源：[Schema](internal/schema/oauth_schema.py#L9)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| code | string | 必填 |
| state | string | 必填 |

### OpenAPIChatReq

开放API聊天接口请求结构体。来源：[Schema](internal/schema/openapi_schema.py#L13)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| app_id | string | 必填；UUID |
| end_user_id | string | 默认 `""`；可省略；UUID |
| conversation_id | string | 默认 `""`；另有自定义字段校验 |
| query | string | 默认 `""`；必填 |
| image_urls | array | 默认 `[]`；另有自定义字段校验 |
| stream | boolean | 默认 `true` |

### UpdateWechatConfigReq

更新微信配置请求。来源：[Schema](internal/schema/platform_schema.py#L41)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| wechat_app_id | string | 默认 `""`；可省略 |
| wechat_app_secret | string | 默认 `""`；可省略 |
| wechat_token | string | 默认 `""`；可省略 |

### GetSegmentsWithPageReq

获取文档片段列表请求。来源：[Schema](internal/schema/segment_schema.py#L14)。

另含公共分页参数 current_page、page_size。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| search_word | string | 默认 `""`；可省略 |

### UpdateSegmentEnabledReq

更新文档片段启用状态请求。来源：[Schema](internal/schema/segment_schema.py#L101)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| enabled | boolean | 另有自定义字段校验 |

### CreateSegmentReq

创建文档片段请求结构。来源：[Schema](internal/schema/segment_schema.py#L111)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| content | string | 必填 |
| keywords | array | 另有自定义字段校验 |

### UpdateSegmentReq

更新文档片段请求。来源：[Schema](internal/schema/segment_schema.py#L139)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| content | string | 必填 |
| keywords | array | 另有自定义字段校验 |

### UploadFileReq

上传文件请求。来源：[Schema](internal/schema/upload_file_schema.py#L11)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| file | file | 必填；FileSize(max_size=15 * 1024 * 1024)；FileAllowed(ALLOWED_DOCUMENT_EXTENSION) |

### UploadImageReq

上传图片请求结构体。来源：[Schema](internal/schema/upload_file_schema.py#L45)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| file | file | 必填；FileSize(max_size=15 * 1024 * 1024)；FileAllowed(ALLOWED_IMAGE_EXTENSION) |

### WebAppChatReq

WebApp对话请求结构体。来源：[Schema](internal/schema/web_app_schema.py#L15)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| conversation_id | string | 默认 `""`；可省略；UUID |
| query | string | 默认 `""`；必填 |
| image_urls | array | 默认 `[]`；另有自定义字段校验 |

### GetConversationsReq

获取WebApp会话列表请求结构体。来源：[Schema](internal/schema/web_app_schema.py#L43)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| is_pinned | boolean | 默认 `false` |

### CreateWorkflowReq

创建工作流基础请求。来源：[Schema](internal/schema/workflow_schema.py#L21)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| name | string | 必填；Length(max=50) |
| tool_call_name | string | 必填；Length(max=50)；正则校验，见 Schema |
| icon | string | 必填；自定义 workflow_icon |
| description | string | 必填；Length(max=1024) |

### UpdateWorkflowReq

创建工作流基础请求。来源：[Schema](internal/schema/workflow_schema.py#L42)。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| name | string | 必填；Length(max=50) |
| tool_call_name | string | 必填；Length(max=50)；正则校验，见 Schema |
| icon | string | 必填；自定义 workflow_icon |
| description | string | 必填；Length(max=1024) |

### GetWorkflowsWithPageReq

获取工作流分页列表数据请求结构。来源：[Schema](internal/schema/workflow_schema.py#L94)。

另含公共分页参数 current_page、page_size。

| 字段 | 类型 | 校验与默认值 |
| --- | --- | --- |
| status | string | 默认 `""`；可省略；AnyOf(WorkflowStatus.__members__.values()) |
| search_word | string | 默认 `""`；可省略 |

## 响应字段参考

这些结构描述 data 中的对象；数组/分页封装由路由目录标注。UUID 序列化为字符串，时间字段通常是秒级 Unix 时间戳；值为 0 或空字符串可能表示尚未发生。原始 Schema 的 dump_default 是序列化缺省值，不是创建请求的默认值。


### GetCurrentUserResp

获取当前登录账号信息响应。来源：[Schema](internal/schema/account_schema.py#L13)。

| 字段 | 类型 |
| --- | --- |
| id | string(uuid) |
| name | string |
| email | string |
| avatar | string |
| last_login_at | integer |
| last_login_ip | string |
| created_at | integer |

### GetApiKeysWithPageResp

获取API秘钥分页列表数据。来源：[Schema](internal/schema/api_key_schema.py#L33)。

| 字段 | 类型 |
| --- | --- |
| id | string(uuid) |
| api_key | string |
| is_active | boolean |
| remark | string |
| updated_at | integer |
| created_at | integer |

### GetApiToolProviderResp

获取API工具提供者响应信息。来源：[Schema](internal/schema/api_tool_schema.py#L79)。

| 字段 | 类型 |
| --- | --- |
| id | string(uuid) |
| name | string |
| icon | string |
| openapi_schema | string |
| headers | array |
| created_at | integer |

### GetApiToolResp

获取API工具参数详情响应。来源：[Schema](internal/schema/api_tool_schema.py#L100)。

| 字段 | 类型 |
| --- | --- |
| id | string(uuid) |
| name | string |
| description | string |
| inputs | array |
| provider | object |

### GetApiToolProvidersWithPageResp

获取API工具提供者分页列表数据响应。来源：[Schema](internal/schema/api_tool_schema.py#L126)。

| 字段 | 类型 |
| --- | --- |
| is_mcp | boolean |
| id | string(uuid) |
| name | string |
| icon | string |
| description | string |
| headers | array |
| tools | array |
| created_at | integer |

### GetAppsWithPageResp

获取应用分页列表数据响应结构。来源：[Schema](internal/schema/app_schema.py#L53)。

| 字段 | 类型 |
| --- | --- |
| id | string(uuid) |
| name | string |
| icon | string |
| description | string |
| preset_prompt | string |
| model_config | object |
| status | string |
| updated_at | integer |
| created_at | integer |

### GetAppResp

获取应用基础信息响应结构。来源：[Schema](internal/schema/app_schema.py#L84)。

| 字段 | 类型 |
| --- | --- |
| id | string(uuid) |
| debug_conversation_id | string(uuid) |
| name | string |
| icon | string |
| description | string |
| status | string |
| draft_updated_at | integer |
| updated_at | integer |
| created_at | integer |

### GetPublishHistoriesWithPageResp

获取应用发布历史配置列表分页数据。来源：[Schema](internal/schema/app_schema.py#L116)。

| 字段 | 类型 |
| --- | --- |
| id | string(uuid) |
| version | integer |
| created_at | integer |

### GetDebugConversationMessagesWithPageResp

获取调试会话消息列表分页响应结构体。来源：[Schema](internal/schema/app_schema.py#L182)。

| 字段 | 类型 |
| --- | --- |
| id | string(uuid) |
| conversation_id | string(uuid) |
| query | string |
| image_urls | array |
| answer | string |
| total_token_count | integer |
| latency | number |
| agent_thoughts | array |
| created_at | integer |

### GetAssistantAgentMessagesWithPageResp

获取辅助智能体消息列表分页响应结构。来源：[Schema](internal/schema/assistant_agent_schema.py#L48)。

| 字段 | 类型 |
| --- | --- |
| id | string(uuid) |
| conversation_id | string(uuid) |
| query | string |
| image_urls | array |
| answer | string |
| total_token_count | integer |
| latency | number |
| agent_thoughts | array |
| created_at | integer |

### PasswordLoginResp

账号密码授权认证响应结构。来源：[Schema](internal/schema/auth_schema.py#L24)。

| 字段 | 类型 |
| --- | --- |
| access_token | string |
| expire_at | integer |

### GetBuiltinAppCategoriesResp

获取内置应用分类列表响应。来源：[Schema](internal/schema/builtin_app_schema.py#L12)。

| 字段 | 类型 |
| --- | --- |
| category | string |
| name | string |

### GetBuiltinAppsResp

获取内置应用实体列表响应。来源：[Schema](internal/schema/builtin_app_schema.py#L22)。

| 字段 | 类型 |
| --- | --- |
| id | string |
| category | string |
| name | string |
| icon | string |
| description | string |
| source_url | string |
| source_name | string |
| source_license | string |
| model_config | object |
| created_at | integer |

### GetConversationMessagesWithPageResp

获取指定会话消息列表分页数据响应结构。来源：[Schema](internal/schema/conversation_schema.py#L21)。

| 字段 | 类型 |
| --- | --- |
| id | string(uuid) |
| conversation_id | string(uuid) |
| query | string |
| image_urls | array |
| answer | string |
| total_token_count | integer |
| latency | number |
| agent_thoughts | array |
| created_at | integer |

### GetDatasetResp

获取知识库详情响应结构。来源：[Schema](internal/schema/dataset_schema.py#L36)。

| 字段 | 类型 |
| --- | --- |
| id | string(uuid) |
| name | string |
| icon | string |
| description | string |
| document_count | integer |
| hit_count | integer |
| related_app_count | integer |
| character_count | integer |
| updated_at | integer |
| created_at | integer |

### GetDatasetsWithPageResp

获取知识库分页列表响应数据。来源：[Schema](internal/schema/dataset_schema.py#L88)。

| 字段 | 类型 |
| --- | --- |
| id | string(uuid) |
| name | string |
| icon | string |
| description | string |
| document_count | integer |
| related_app_count | integer |
| character_count | integer |
| updated_at | integer |
| created_at | integer |

### GetDatasetQueriesResp

获取知识库最近查询响应结构。来源：[Schema](internal/schema/dataset_schema.py#L134)。

| 字段 | 类型 |
| --- | --- |
| id | string(uuid) |
| dataset_id | string(uuid) |
| query | string |
| source | string |
| created_at | integer |

### CreateDocumentsResp

创建文档列表响应结构。来源：[Schema](internal/schema/document_schema.py#L126)。

| 字段 | 类型 |
| --- | --- |
| documents | array |
| batch | string |

### GetDocumentResp

获取文档基础信息响应结构。来源：[Schema](internal/schema/document_schema.py#L144)。

| 字段 | 类型 |
| --- | --- |
| id | string(uuid) |
| dataset_id | string(uuid) |
| name | string |
| segment_count | integer |
| character_count | integer |
| hit_count | integer |
| position | integer |
| enabled | boolean |
| disabled_at | integer |
| status | string |
| error | string |
| updated_at | integer |
| created_at | integer |

### GetDocumentsWithPageResp

获取文档分页列表响应结构。来源：[Schema](internal/schema/document_schema.py#L194)。

| 字段 | 类型 |
| --- | --- |
| id | string(uuid) |
| name | string |
| character_count | integer |
| hit_count | integer |
| position | integer |
| enabled | boolean |
| disabled_at | integer |
| status | string |
| error | string |
| updated_at | integer |
| created_at | integer |

### AuthorizeResp

第三方授权认证响应结构。来源：[Schema](internal/schema/oauth_schema.py#L15)。

| 字段 | 类型 |
| --- | --- |
| access_token | string |
| expire_at | integer |

### GetWechatConfigResp

获取微信配置响应结构。来源：[Schema](internal/schema/platform_schema.py#L14)。

| 字段 | 类型 |
| --- | --- |
| app_id | string(uuid) |
| url | string |
| ip | string |
| wechat_app_id | string |
| wechat_app_secret | string |
| wechat_token | string |
| status | string |
| updated_at | integer |
| created_at | integer |

### GetSegmentsWithPageResp

获取文档片段列表响应结构。来源：[Schema](internal/schema/segment_schema.py#L21)。

| 字段 | 类型 |
| --- | --- |
| id | string(uuid) |
| document_id | string(uuid) |
| dataset_id | string(uuid) |
| position | integer |
| content | string |
| keywords | array |
| character_count | integer |
| token_count | integer |
| hit_count | integer |
| enabled | boolean |
| disabled_at | integer |
| status | string |
| error | string |
| updated_at | integer |
| created_at | integer |

### GetSegmentResp

获取文档详情响应结构。来源：[Schema](internal/schema/segment_schema.py#L60)。

| 字段 | 类型 |
| --- | --- |
| id | string(uuid) |
| document_id | string(uuid) |
| dataset_id | string(uuid) |
| position | integer |
| content | string |
| keywords | array |
| character_count | integer |
| token_count | integer |
| hit_count | integer |
| hash | string |
| enabled | boolean |
| disabled_at | integer |
| status | string |
| error | string |
| updated_at | integer |
| created_at | integer |

### UploadFileResp

上传文件接口响应接口。来源：[Schema](internal/schema/upload_file_schema.py#L20)。

| 字段 | 类型 |
| --- | --- |
| id | string(uuid) |
| account_id | string(uuid) |
| name | string |
| key | string |
| size | integer |
| extension | string |
| mime_type | string |
| created_at | integer |

### GetConversationsResp

获取WebApp会话列表响应结构体。来源：[Schema](internal/schema/web_app_schema.py#L48)。

| 字段 | 类型 |
| --- | --- |
| id | string(uuid) |
| name | string |
| summary | string |
| created_at | integer |

### GetWorkflowResp

获取工作流详情响应结构。来源：[Schema](internal/schema/workflow_schema.py#L63)。

| 字段 | 类型 |
| --- | --- |
| id | string(uuid) |
| name | string |
| tool_call_name | string |
| icon | string |
| description | string |
| status | string |
| is_debug_passed | boolean |
| node_count | integer |
| published_at | integer |
| updated_at | integer |
| created_at | integer |

### GetWorkflowsWithPageResp

获取工作流分页列表数据响应结构。来源：[Schema](internal/schema/workflow_schema.py#L103)。

| 字段 | 类型 |
| --- | --- |
| id | string(uuid) |
| name | string |
| tool_call_name | string |
| icon | string |
| description | string |
| status | string |
| is_debug_passed | boolean |
| node_count | integer |
| published_at | integer |
| updated_at | integer |
| created_at | integer |

## 文档维护

新增或调整接口时，同步核对 [router.py](internal/router/router.py)、对应 handler、Schema 和 service。路由存在不等于部署环境已具备模型/存储等依赖。新增设置及 MCP 使用手写校验，因此不会出现在 WTForms Schema 表内，字段以前文专节为准。本轮为文档补全，不改变接口行为。
