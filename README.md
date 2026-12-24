# 语询 Talk2Query

> LLM 驱动的自然语言查询工作台  
> Talk in natural language. Query with LLM.

当前版本：**v1.2.0**

![CI](https://github.com/KunWu5/talk2query/actions/workflows/ci.yml/badge.svg)

一个完整的 **前端 → FastAPI → DuckDB** 自然语言问数项目。用户输入问题后，后端依次完成：

```text
自然语言问题
  → BM25 + 向量混合 + RRF + 重排（表结构 / 字段说明 / 指标口径）
  → 拼接提示词
  → LLM 生成 SQL
  → AST 级只读校验
  → DuckDB 执行
  → SSE 阶段事件 + 结果表格 + 自然语言总结
```

前端只负责展示，不直接连数据库、不直接调模型。

## 架构

```mermaid
flowchart LR
    U[用户] --> F[浏览器工作台<br/>只负责展示与交互]

    subgraph S[FastAPI 服务端]
        A[API 统一入口]
        R[RAG 检索<br/>BM25 + 向量 + RRF + 重排]
        L[LLM<br/>生成 SQL]
        G[SQL 守卫<br/>AST / 白名单 / 只读]
        D[(DuckDB<br/>本地分析数据)]
        Q[数据源与质量<br/>profile / 全量检查]
        C[数据标准化<br/>清洗规则 / 前后预览]
        K[(Redis 缓存<br/>问题 + schema 版本)]
        E[全量 CSV<br/>流式导出]
        H[(审计日志<br/>时延 / 缓存 / token)]
        M[日志与监控面板<br/>P95 / 命中率 / 成本]
        A --> R --> L --> G --> D
        A --> Q
        A --> C --> D
        A --> K
        K -.缓存命中.-> A
        A --> E
        A --> H --> M
    end

    F -->|/api/ask 或 /stream| A
    F -->|/api/import| C
    F -->|/api/export| E
    D -->|结果| A
    A -->|JSON / SSE 阶段事件| F
```

前端不直接连数据库、不直接调模型。数据库文件、模型密钥、SQL 校验和审计都留在服务端；导入时可选标准化规则并预览前后样例；查询支持 SSE 阶段流式返回与 Redis 缓存，导出走独立的服务端流式接口，不受页面 1000 行展示限制。

## 界面预览

### 工作台：提问、SQL、结果、解读

![工作台](docs/screenshots/01-workbench.png)

### 查询结果图表

![结果图表](docs/screenshots/02-chart.png)

### 结果自检：疑似口径提示

![结果自检](docs/screenshots/07-selfcheck.png)

### 查询历史与收藏

![查询历史](docs/screenshots/03-history.png)

### 全量数据质量检查

![全量质量检查](docs/screenshots/04-quality.png)

### 导入时数据标准化与预览

![数据标准化](docs/screenshots/05-cleaning.png)

### 查询日志与可观测性

![查询日志与监控](docs/screenshots/06-dashboard.png)

## 功能

- **全栈链路**：浏览器 → FastAPI `/api/ask` 或 `/api/ask/stream` → DuckDB → 结果返回
- **工作台布局**：左侧深色导航切换 工作台 / 数据源 / 导入数据 / 查询历史 / 日志分析 / 链路状态，全部内嵌在主区；链路状态页以 7 步时间线展示并随提问更新，顶部显示当前视图标题与后端连接状态
- **数据源管理**：ZIP/CSV/Excel 导入、类型推断、关系编辑、profile 切换/删除/重新导入
- **数据标准化**：导入时可选择去空格、空字符串转 NULL、数字清洗、日期统一与去重，并预览前后样例
- **Schema 驱动**：换表只改 `schema.yaml`，不改 Python 代码
- **RAG 检索**：BM25 + bge-small-zh 向量召回 + RRF 融合 + bge-reranker 重排，支持 `bm25 / hybrid / hybrid_rerank` 三种模式
- **字段存在性校验**：生成 SQL 前检查问题中的支付方式、品类、卖家、评价等概念；当前数据源缺字段时直接提示，不静默替换成其他维度
- **结果自检**：查询返回后按规则检查标量题返回多行、问题含年份但 SQL 无时间过滤、聚合/维度缺失、前 N 条缺 LIMIT、缺排序、空结果，命中时在结果页、查询历史与日志看板标注“疑似口径”，只提示不阻断；准确率仍以冻结题集评测为准
- **流式与缓存**：`/api/ask/stream` SSE 推送阶段状态和结果；Redis 查询缓存，未配置 Redis 时自动降级为进程内 TTL 缓存
- **可观测性**：审计记录缓存命中、首 token 延迟、总时延、接口返回的输入/输出 Tokens 与按单价折算成本，`/dashboard` 展示平均/P95 时延、缓存命中率、疑似口径数与 Tokens 用量
- **结果口径来源**：结果页可展开查看本次使用的表、关键过滤条件和命中的指标/规则，数据来自本次 SQL 与 RAG 文档
- **SQL 安全**：`sqlglot` AST 校验、表白名单、只读执行、超时与行数限制
- **多轮追问**：保留最近 3 轮上下文，支持「只看 SP 呢」「按月拆开呢」
- **查询历史**：当前数据源历史，支持最近/收藏切换、成功/失败/疑似筛选、关键词搜索、每页 10 条分页（可输入页码跳转）、SQL/错误详情展开、一键重跑
- **结果操作**：复制结果、下载完整 CSV（服务端流式导出，不受 1000 行展示限制）；支持柱状图、条形图、折线图、面积图、饼图、环形图、散点图、漏斗图、直方图、热力图、箱线图和组合图
- **数据质量**：导入样本检查 + 全量行数/空值/唯一值/关系覆盖率扫描
- **结果解读**：按「事实 / 业务发现 / 验证建议」三段输出，业务发现不只复述最高/最低，而是指出集中度、结构差异或风险，并明确提示需要补充的数据
- **查询审计**：每次请求记录问题、SQL、状态、行数和耗时（审计日志使用独立 SQLite 文件）
- **失败分析面板**：`/dashboard` 展示成功率、失败原因和最近查询
- **评测**：规则适配器 60 题；Olist 严格防泄露新增 30 题（DeepSeek 29/30、Qwen-Plus 27/30）；检索 20 题；口径见「测试与评测」
- **测试与 CI**：pytest（45 个测试）+ GitHub Actions
- **Docker**：`docker compose up --build` 一条命令启动

## 目录结构

```text
talk2query/
├── .github/workflows/ci.yml   # GitHub Actions：pytest + 评测
├── Dockerfile
├── docker-compose.yml
├── .dockerignore
├── .env.example
├── README.md
├── index.html                 # 前端页面
├── src/
│   ├── config.js              # API 地址
│   ├── styles.css
│   └── main.js                # 只负责调用后端与渲染
├── backend/
│   ├── main.py                # FastAPI 路由 + 静态页面托管
│   ├── schema.yaml            # 默认销售 demo 的 schema
│   ├── schema_olist.yaml      # Olist 电商数据集的 schema
│   ├── env.py                 # 本地 .env 自动加载
│   ├── import_profile.py      # 上传文件分析、类型推断、schema 草稿
│   ├── schema_draft.py        # 大模型补充指标/规则/示例
│   ├── profile_store.py       # 导入 profile 的保存与切换
│   ├── schema_loader.py       # 读取 schema，生成提示词与知识库
│   ├── schema_validate.py     # 启动时校验 schema
│   ├── make_demo_data.py      # 生成完全虚构的演示数据
│   ├── build_db.py            # 按 schema 从 CSV/Excel 生成 DuckDB
│   ├── build_olist_db.py      # 从 Olist archive.zip 构建 DuckDB
│   ├── knowledge.py           # BM25 / 混合检索 / 重排调度
│   ├── query_guard.py         # 问题与 schema 字段存在性校验
│   ├── query_context.py       # 结果页口径来源提取
│   ├── result_check.py        # 结果自检：疑似口径/粒度/时间范围规则
│   ├── cache.py               # Redis / 进程内查询缓存
│   ├── vector_retrieval.py    # FastEmbed + FAISS + RRF + cross-encoder
│   ├── sql_guard.py           # sqlglot AST 只读校验
│   ├── executor.py            # DuckDB 只读执行
│   ├── audit.py               # 查询审计日志与统计
│   ├── llm_adapter.py         # 规则版 / OpenAI 兼容适配器
│   ├── dashboard.html         # 查询日志与失败分析
│   ├── requirements.txt
│   ├── eval/                  # SQL 评测 + 20 题检索评测
│   └── tests/                 # pytest 单测 + 换表 fixture
└── data/                      # 本地数据目录（不提交到 Git）
    ├── riyhua_sample.xlsx     # make_demo_data.py 生成的演示数据
    └── riyhua.duckdb         # 由演示数据生成的 DuckDB
```

## 快速开始

### 本地运行

```bash
pip install -r backend/requirements.txt
python backend/make_demo_data.py
uvicorn backend.main:app --reload --port 8000
```

打开 <http://localhost:8000>：

- 页面由 FastAPI 直接托管
- 点击「后端自检」可在不调用模型的情况下验证 SQL 校验与 DuckDB 执行
- 日志分析页：<http://localhost:8000/dashboard>

本地运行会自动读取项目根目录的 `.env`；没有 `.env` 时使用 `RuleBasedAdapter`，无需 API Key。接入自己的模型：

```bash
export LLM_PROVIDER=openai
export LLM_BASE_URL=https://your-endpoint/v1
export LLM_API_KEY=your_key
export LLM_MODEL=your_model
```

DeepSeek 示例：

```bash
export LLM_PROVIDER=openai
export LLM_BASE_URL=https://api.deepseek.com/v1
export LLM_MODEL=deepseek-chat
export LLM_API_KEY=sk-你的key
```

> 本地直连模型时可在 `.env` 设置 `LLM_TRUST_ENV=false` 跳过系统代理；需要走代理时设为 `true`。

> 总结由模型生成，可能出现误读。页面会提示「数字以结果表为准」，后端也会限制模型只引用查询结果中的行名和数值，并使用低温度生成。

### Docker

```bash
docker compose up --build
```

镜像启动时会检查 `data/riyhua.duckdb`，没有则自动生成演示数据。  
`docker-compose.yml` 会同时启动应用和 Redis，并把 `./data` 挂载到容器；页面导入的 profile 会保存在本机，重启不丢。  
打开 <http://localhost:8000>，导入功能也在同一个页面完成，不需要另开端口。

需要接入模型时，复制 `.env.example` 为 `.env`，填入 `LLM_PROVIDER=openai` 和对应配置，再重新启动 Compose。

国内构建如果 pip 下载很慢，可以指定 PyPI 镜像：

```bash
PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple docker compose up --build
```

PowerShell：

```powershell
$env:PIP_INDEX_URL="https://pypi.tuna.tsinghua.edu.cn/simple"
docker compose up --build
```

## API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 健康检查，返回适配器、表名、检索与缓存状态 |
| GET | `/api/schema` | 表结构、知识库、schema 配置 |
| POST | `/api/ask` | 输入 `{"question": "..."}`，返回 RAG 片段、SQL、结果、总结 |
| POST | `/api/ask/stream` | 同 `/api/ask`，SSE 流式返回阶段状态、SQL、摘要和最终结果 |
| GET | `/api/selftest` | 不调用模型，执行一条后端自检 SQL |
| GET | `/api/logs` | 查询统计、失败原因、最近记录；支持 `status`、`q`、`limit`、`offset` 筛选与分页 |
| GET | `/api/history` | 当前数据源最近查询；`favorites=1` 只看收藏 |
| POST | `/api/history/{id}/favorite` | 收藏/取消收藏，body `{"favorite": true}` |
| POST | `/api/export` | 服务端全量 CSV 导出，body `{"sql": "...", "filename": "..."}` |
| POST | `/api/profiles/{name}/quality` | 全量数据质量检查 |
| GET | `/dashboard` | 查询日志与失败分析面板 |

请求示例：

```bash
curl -X POST http://localhost:8000/api/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"按区域统计销售额，从高到低排列"}'
```

## 换一张表怎么跑

后端是 schema 驱动的。换一张结构不同的表，只需要改 `backend/schema.yaml`：

1. 修改 `tables`：表名、字段、字段类型、Excel 文件与 sheet 名
2. 修改 `relationships`：表之间怎么 JOIN
3. 修改 `metrics` 和 `rules`：业务指标与口径
4. 修改 `templates`：规则版适配器的 SQL 模板（也可以只用 LLM 适配器）
5. 运行：

   ```bash
   python backend/build_db.py
   uvicorn backend.main:app --reload --port 8000
   ```

启动时会自动校验：

- 表名、字段名是否重复
- 字段类型是否支持
- `relationships` 引用的表和字段是否存在
- `templates` 的正则是否能编译、SQL 是否能解析、是否只访问白名单表
- DuckDB 数据库是否存在，表和字段是否匹配

配置有误会直接启动失败，并给出具体错误位置。

仓库里有一个可直接运行的换表示例：

```bash
python backend/build_db.py --schema backend/tests/fixtures/schema_orders.yaml
SCHEMA_PATH=backend/tests/fixtures/schema_orders.yaml uvicorn backend.main:app --port 8000
```

示例数据是 36 行电商订单，只有一张 `orders` 表，字段为品类、渠道、下单日期、金额等。

> `backend/eval/questions.json` 的 60 题是针对当前日化数据的，换表后需要按新 schema 重新准备评测题。

## 页面导入数据（CSV / Excel / ZIP）

左侧导航 **导入数据** 可以在不重启服务的情况下导入：

- 单个 CSV / Excel：单表导入
- ZIP：一次导入多张 CSV / Excel 表，并推断候选关系
- Olist 的 `archive.zip` 可以直接导入

流程：

1. 选择文件
2. 自动分析字段类型、空值、样例值；ZIP 会列出所有表
3. 单表可点 **AI 建议**，让大模型补充指标、规则和示例问题
4. 核对字段类型、表名和关系候选；多表可以删除或新增关系
5. 自动生成 `data/profiles/<name>/schema.yaml` 与 `data/profiles/<name>/data.duckdb`
6. 当前服务立即切换到新数据源，不需要新开端口

左侧导航 **数据源** 可以查看所有导入的 profile，切换或删除；删除当前数据源会自动回到默认 schema。  
点 **详情** 可以查看表、字段、关系、数据质量和指标口径；**重新导入** 会用新文件覆盖同名 profile。

多表导入会检查每条关系：

- 覆盖率：子表键在父表中能找到的比例（按完整键集合）
- 父键唯一性：父表连接键是否唯一（前 2,000 行样本）
- 子键空值率（前 2,000 行样本）

质量结果会写入 schema，并在数据源详情里展示；质量低只警告，不阻塞导入。

数据源详情里的 **全量检查** 会直接扫描 DuckDB：表行数、字段空值率、唯一值、主键候选和关系覆盖率，适合导入后复核。

左侧导航 **查询历史** 可以查看当前数据源的历史记录：支持「最近查询 / 我的收藏」切换、成功/失败筛选、关键词搜索（问题 / SQL / 错误）、每页 10 条分页与输入页码跳转；点击记录展开 SQL/错误详情，可重新执行、复制 SQL 或回填问题。星标可收藏，收藏列表单独查看。历史按数据源隔离，并记录耗时与执行状态。

查询结果支持 **复制结果**（制表符，可直接粘贴 Excel）和 **下载 CSV**（UTF-8 BOM，Excel 打开不乱码）。CSV 通过服务端 `/api/export` 流式导出完整结果，不受查询接口 1000 行限制；默认上限 200 万行、60 秒。结果表上方还可以打开 **图表**，按场景自动推荐柱状图、条形图、折线图、面积图、饼图、环形图、散点图、漏斗图、直方图、热力图、箱线图和组合图。

提问后可以继续追问，例如先问「各州销售额排行」，再问「只看 SP 呢」「按月拆开呢」。输入框下方会显示「基于上一问」，点 **新对话** 清空上下文。

导入的数据和 profile 都在 `data/` 下，已被 `.gitignore` 忽略，不会上传。

Docker 运行时会把 `./data` 挂载到容器里，所以导入的 profile 在重启后仍然存在。

> 当前 ZIP 支持 CSV/XLSX 文件，暂不支持子目录和 Excel 多 sheet。  
> 多表关系为同名键候选，确认前可以手动删除或新增。  
> 如果启动时设置了 `SCHEMA_PATH`，页面切换只在本次运行有效；重启后会回到 `SCHEMA_PATH` 指定的 schema。

## 使用 Olist 公开数据集

仓库附带一份可直接使用的 Olist 巴西电商 schema，但**不包含数据**。

> 数据来源：Olist Brazilian E-Commerce Public Dataset，遵循 CC BY-NC-SA 4.0。  
> 数据不随仓库分发，请自行下载并遵守原数据集许可。

数据包含：

- 99,441 个订单
- 112,650 条订单明细
- 103,886 条支付记录
- 99,224 条评价
- 99,441 个客户、32,951 个商品、3,095 个卖家

### 1. 构建 DuckDB

把 `archive.zip` 放到 `data/archive.zip`，然后：

```bash
python backend/build_olist_db.py --zip "data/archive.zip"
```

生成：

```text
data/olist.duckdb
data/olist_csv/*.csv
```

建库后可以先单独跑参考 SQL 冒烟检查：

```bash
python eval/olist_smoke.py --db data/profiles/olist/data.duckdb
```

### 2. 用 Olist schema 启动

PowerShell：

```powershell
$env:SCHEMA_PATH="backend/schema_olist.yaml"
uvicorn backend.main:app --reload --port 8000
```

Bash：

```bash
SCHEMA_PATH=backend/schema_olist.yaml uvicorn backend.main:app --reload --port 8000
```

打开 <http://localhost:8000>，可以直接问：

```text
各州销售额排行
各品类的商品销售额
支付方式分布
每月订单数和销售额
延迟交付率是多少
卖家销售额 Top 10
```

Olist 的表关系、指标口径和 SQL 模板都写在 `backend/schema_olist.yaml` 里，默认的 `schema.yaml` 不受影响。

> Olist 是多表数据集，推荐直接在 8000 首页上传 `archive.zip`，由多表导入自动识别 9 张表并推断关系。上面的 8001 只是独立启动 Olist profile 的备用方式，可以不用。

## 数据说明

- **仓库不包含任何业务数据**
- 首次运行生成 2,000 行完全虚构的演示数据：

  ```bash
  python backend/make_demo_data.py
  ```

- 使用自己的数据：
  1. 修改 `backend/schema.yaml` 里的 `source.file` / `source.sheet`
  2. 把 Excel 放到对应路径
  3. 运行：

  ```bash
  python backend/build_db.py
  ```

- `data/` 已在 `.gitignore` 中，不会被提交。

## 指标口径

| 指标 | 口径 |
|---|---|
| 销售额 / GMV | `SUM(金额)`，不需要用单价求和 |
| 订单数 | `COUNT(DISTINCT 订单编码)`，订单表是明细行 |
| 客户数 | `COUNT(DISTINCT 客户编码)` |
| 销量 | `SUM(订购数量)` |
| 客单价 | `SUM(金额) / COUNT(DISTINCT 订单编码)` |

两条强制归一化规则：

1. **区域**：统一用 `REPLACE("所在区域", ' ', '')` 去空格合并，把 `西 区` 合并进 `西区`
2. **商品**：商品名称只有 `商品1`~`商品122` 占位名，商品维度查询必须同时输出 `商品小类` 和 `商品大类`

## 安全设计

SQL 生成后不会直接执行，必须通过 `backend/sql_guard.py`：

- 只允许 `SELECT` / `WITH`
- 禁止多条 SQL 语句
- 禁止 `INSERT/UPDATE/DELETE/DROP/CREATE` 等写操作
- 禁止访问外部文件（`read_csv` 等）
- 只允许访问 schema 中声明的白名单表
- DuckDB 只读连接 + 禁止外部文件访问（`enable_external_access=false`）
- 外层强制 `LIMIT`，已有 `LIMIT` 也不能突破上限
- 查询超时中断和最大返回行数限制
- 每条 SQL 执行前先写 `running` 审计记录，结束后更新为 success/error

> 当前 `/api/ask`、`/api/export` 和 `/dashboard` 没有鉴权，适合本地演示。公网部署请加 API Key、限流和反向代理鉴权。

## 已知限制

- 查询展示和复制结果最多 1000 行；完整明细请用「下载 CSV」。
- `/api/export` 默认最多 200 万行、60 秒；超过上限会报错，不会静默截断。
- 导出 SQL 仍会经过只读校验和白名单检查，不能导出未授权表。
- 查询历史只显示升级后带 profile 的记录；旧日志没有数据源信息。
- SSE 的 `summary_delta` 目前按句分块推送，不是模型 token 级流式。
- 缓存默认是单实例 Redis / 进程内 TTL，没有做集群和分布式失效。
- 当前是本地单用户版本，无登录、权限、审计归档和定时任务。

## 流式输出与可观测性

`/api/ask/stream` 使用 SSE 推送：

```text
status        阶段状态：检索 / 生成 SQL / 校验 / 执行 / 解读
docs          检索到的 schema / 指标 / 规则
sql           生成的 SQL
summary_delta 解读文本分块
result        完整结果
done          结束标记
```

查询结果会缓存：

```text
Redis 可用：使用 Redis
Redis 不可用：自动降级为进程内 TTL 缓存
缓存键包含：问题、最近 3 轮上下文、当前 profile、schema 版本
```

`/dashboard` 额外展示：

```text
缓存命中率
平均时延 / P95 时延 / 平均首 Token
输入 Tokens / 输出 Tokens / 总 Tokens
调用成本
```

最近查询支持「状态筛选（全部 / 失败 / 成功）+ 关键词搜索（问题 / SQL / 错误）+ 每页 20 条分页（可输入页码跳转）」，行内单行截断、点击展开完整问题与 SQL / 错误；失败原因分布默认 Top 5，可展开全部，点击某条错误即按该错误筛选失败记录。

Tokens 来自模型接口返回的 `usage`（`prompt_tokens` / `completion_tokens`），一次提问的两次模型调用（生成 SQL + 结果解读）累加记录；缓存命中不调用模型，记为 0。

成本按可配置单价折算：

```text
成本 = prompt_tokens / 1e6 × LLM_PRICE_IN + completion_tokens / 1e6 × LLM_PRICE_OUT
单价单位：元 / 百万 Token；未配置时成本为 0。例如 DeepSeek V4-Flash（`deepseek-chat`）：

```text
LLM_PRICE_IN=1     # 输入，按缓存未命中价估算（缓存命中实际更低）
LLM_PRICE_OUT=2    # 输出
```
```

接口未返回 `usage`（如规则版适配器）时，退回按字符数 ÷ 4 估算输入 Tokens，并在响应 `usage.estimated` 标记，仅作趋势参考。

## 检索评测

```bash
python backend/eval/evaluate_retrieval.py
```

对比三种模式：

```text
bm25
hybrid          BM25 + 向量 + RRF
hybrid_rerank   hybrid + bge-reranker
```

Olist 20 题检索集结果：

| 模式 | hit@5 | hit@3 | MRR |
|---|---:|---:|---:|
| BM25 | 20/20 | 19/20 | 0.8958 |
| Hybrid | 20/20 | 19/20 | 0.9267 |
| Hybrid + Rerank | 20/20 | 19/20 | 0.9375 |

结论：BM25 在 schema/指标短文本上已经很强；向量召回主要改善排序质量；重排能继续提升 MRR，但会增加延迟，因此保留为可切换模式。

首次使用需要准备 FastEmbed 模型：

```text
BAAI/bge-small-zh-v1.5
BAAI/bge-reranker-v2-m3-int8
```

默认从 HuggingFace 下载；也可以设置 `EMBEDDING_MODEL_PATH` 和 `RERANK_MODEL_PATH` 指向本地模型目录。

## 测试与评测

三套评测口径不能混：

| 评测 | 被测对象 | 题量 | 判定方式 | 成绩 |
|---|---|---:|---|---|
| 规则适配器 | `RuleBasedAdapter` | 60 | 模板匹配 / AST 等价 | 60/60 |
| Olist 严格防泄露（DeepSeek） | DeepSeek API（`deepseek-chat`） | 新增 30 | 冻结参考 SQL + DuckDB 执行结果比对 | 29/30 |
| Olist 严格防泄露（Qwen） | 阿里云百炼（`qwen-plus`） | 新增 30 | 同上 | 27/30 |
| Olist 全量诊断 | DeepSeek API（`deepseek-chat`） | 50 | 同上；历史 20 题题源待核 | 43/50 |
| 检索 | BM25 / Hybrid / Hybrid+Rerank | 20 | hit@5 / MRR | 见「检索评测」 |

说明：

```text
60/60 是规则适配器在模板改写句上的成绩，不代表真实 LLM 效果。
Olist 严格防泄露正式成绩只统计新增 30 题；历史 20 题不计入正式成绩。
此前 28/30 是非严格 RAG 提示词下的内部诊断，不作为正式结果。
```

运行期另有一层「结果自检」：按问题与 SQL 的形态标注疑似口径问题（如标量题返回多行、问 2018 年却无时间过滤），只提示不阻断，也不计入上面的通过率；准确率仍以冻结题集和参考答案为准。

同一套冻结 30 题、严格表结构提示词、关闭缓存的条件下：

```text
DeepSeek（deepseek-chat）：29/30
Qwen-Plus（阿里云百炼）：27/30
```

差异：

```text
DeepSeek 在 low_review_payment 上出现聚合/结果形态错误；
Qwen-Plus 通过该题，但在 top_orders、state_avg_order、
top_products_items 上出现结果缺少数值指标列的错误。
```

性质与限制：

```text
这是同一项目内的自评 / 交叉模型复跑，不是第三方独立盲测；
执行和评分仍由同一方完成；
Olist 是公开数据，无法排除训练集污染；
历史 20 题题源记录不完整，仅作诊断，不计入正式成绩。
```

Olist 真实模型报告：

```text
eval/olist_deepseek_50_strict_report.md
eval/olist_deepseek_50_strict_result.json
eval/olist_qwen_50_strict_report.md
eval/olist_qwen_50_strict_result.json
eval/olist_50_freeze.json
```

运行：

```bash
pytest -q backend/tests
python backend/eval/evaluate.py
```

```bash
# 30 题 Olist 评测（需先切到 olist profile）
python eval/olist_smoke.py --db data/profiles/olist/data.duckdb
python eval/verify_olist_freeze.py
python eval/olist_eval.py
```

评测指标：

- `valid_sql_rate`：生成的 SQL 通过校验的比例
- `ast_accuracy`：与标准 SQL 语法树等价的比例
- `execution_accuracy`：执行结果与标准 SQL 一致的比例

结果写入 `backend/eval/report.json`。GitHub Actions 会在 push / PR 时自动跑测试和评测。

> 当前 100% 是规则适配器与自制评测集的吻合度，不代表通用 LLM 的准确率；切到 OpenAI 兼容适配器后应重新评测。

## 部署

- **Docker**：`docker compose up --build`
- **直接部署**：`uvicorn backend.main:app --host 0.0.0.0 --port 8000`
- **前后端分离**：前端可静态托管，在 `index.html` 中设置 `window.__API_BASE__` 指向后端地址

## 更新记录

- **v1.2.0**：新增结果自检，按规则标注标量多行、时间过滤缺失、聚合/维度缺失、TopN 缺 LIMIT、缺排序、空结果等疑似口径问题；结果页、查询历史与日志看板同步展示，看板新增“疑似口径”卡片与筛选；修复全量质量检查时间显示的时区偏差。
- **v1.1.1**：查询历史与日志分析支持筛选、搜索、分页与页码跳转；侧栏与页面标题统一。
- **v1.0.0**：首版，RAG 检索、SQL 守卫、SSE 流式、Redis 缓存、Olist 评测与监控看板。

## License

MIT
