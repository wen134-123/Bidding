# 投标知识库平台第一版开发PRD

> 两周平台骨架 · 精确到表结构、接口契约与页面元素

- 文档版本：V1.1（2026-12-11：按 16GB 主机锁定生成模型，新增 Markdown 版本）
- 编制日期：2026 年 12 月 10 日
- 实现方：编码代理（按本文档独立实现）
- 配套文档：《全本地投标知识库搭建方案》V1.1

---
## 一、文档说明

本文档是投标知识库平台第一版（下称「第一版」或「平台骨架」）的开发级产品需求文档。读者是实现本项目的编码代理与开发支持人员，目标是拿着本文档可以直接开工，不需要再追问数据格式、接口字段和页面元素。背景、总体架构与分阶段路线见《全本地投标知识库搭建方案》V1.1，本文档只覆盖其中可以在两周内交付的第一版，并把实现细节锁定到表结构、接口契约和页面元素级别。

**表 1-1 标记约定与依据核实情况**

| 标记 | 含义 | 本版已核实的依据 |
|---|---|---|
| [已核实] | 有真实代码、文件或运行结果支撑 | 台账模板列名与行位置（44 列，表头第 2 行、数据自第 3 行起）；用户现有服务端依赖版本（fastapi 0.115.6、uvicorn 0.34.0、python-multipart 0.0.20）；openpyxl 3.1.5 可读写该模板 |
| [未实测] | 设计上确定，但未在目标机器上运行过 | sqlite-vec 在 Apple Silicon 的安装与加载；Ollama 的 bge-m3 嵌入接口返回格式与耗时；PDF 标题识别的字号规则；macOS Vision 文字识别（本版不做） |

凡标注 [未实测] 的项目，实现方须在对应里程碑的第一天用一段最小代码验证，验证结果写进提交说明；验证不通过时按本文档给出的备选方案执行，并在待决策清单中记录。

### 1.1 术语

**表 1-2 术语表**

| 术语 | 含义 |
|---|---|
| 台账 | 投标决策台账，一个投标项目一行，对应数据表 bids |
| 标书文件 / 文件 | 上传到平台的原始文档（招标文件、投标文件、合同、证书等），对应数据表 files |
| 片段 | 文件解析后按标题切分出的一段文本，带文件、页码或段落坐标，对应数据表 file_chunks |
| 写法类内容 | 方案、承诺、案例、流程等写标书时需要参考其表述的段落，类别 content，进入向量索引 |
| 证据类内容 | 证照、资格证明、财务报表、报价表等事实性材料，类别 evidence，不进入向量索引，留待后续结构化抽取 |
| 处理流水线 | 上传后自动执行的解析、切分、分类、去重、向量化过程 |
| 评分卡 | 对一个标讯的竞争力评分，对应数据表 scorecards 与 scorecard_items |

## 二、开工前检查清单

以下条件由业务方与实现方在开工第一天逐条确认，任一未满足须先解决再进入对应里程碑。

**表 2-1 开工前检查清单**

| 序号 | 条件 | 负责方 | 确认方式 |
|---|---|---|---|
| 1 | 主机为一台 Mac（Apple Silicon），内存 16GB 或以上，已安装 Homebrew 与 Python 3.12 | 业务方 | 终端执行 brew -v 与 python3 --version 有版本输出 |
| 2 | 已安装 Ollama 并下载嵌入模型：brew install ollama；ollama pull bge-m3 | 业务方 | ollama list 能看到 bge-m3 |
| 3 | 项目目录 ~/bid-kb-platform 已建立，Python 虚拟环境已创建 | 实现方 | source .venv/bin/activate 后 pip 安装依赖成功 |
| 4 | 台账种子文件《投标决策台账模板.xlsx》（含 12 条预填记录）已放入项目 data/seed/ 目录 | 业务方 | 文件存在且可用 Excel 打开 |
| 5 | 3 份测试文档已就位：1 份文字版 PDF 招标文件、1 份 Word 投标文件、1 份扫描件（本版仅验证其被正确标记为待识别） | 业务方 | 已用公司脱敏工具处理，无敏感信息残留 |
| 6 | 指定平台管理员账号的姓名与用户名 | 业务方 | 书面确认 |
| 7 | 系统设置：防火墙开启、接通电源时不自动休眠、FileVault 开启、Time Machine 备份 | 业务方 | 系统设置截图或现场确认 |

## 三、目标与范围

### 3.1 第一版目标

两周内交付一个内网可用、数据不出公司的平台骨架，使投标专员从第一天起就在平台上工作：台账在线维护并已导入 12 条种子记录；对标讯打分并记录证据位置；上传文件后自动完成解析、切分与向量化；按关键词或语义检索写法类内容并定位到原文。后续版本的字段抽取、组件审核、招标文件解析、报价测算和本地模型组装不在本版范围。

### 3.2 本版范围

**表 3-1 功能范围与优先级**

| 模块 | 功能 | 优先级 | 说明 |
|---|---|---|---|
| 账号与权限 | 登录、退出、会话过期、三角色（管理员 / 投标专员 / 只读）、用户管理、停用账号 | P0 | cookie 会话 + CSRF 令牌 |
| 台账 | 列表与筛选、新建、编辑、查看、删除（仅管理员）、对手报价子表、下拉值约束、报价偏差自动计算、公示链接 | P0 | 字段与 Excel 模板一一对应 |
| 台账 | 导入 Excel（新增或更新）、导出 Excel（与模板同格式） | P0 | 导入 12 条种子记录为验收项 |
| 评分卡 | 新建、打分、权重与阈值可改、证据位置、资格四态、自动给出建议 | P0 | 计算规则与 Excel 评分卡一致 |
| 文件 | 上传（PDF、DOCX）、列表、状态与进度、重新处理、删除、鉴权下载 | P0 | 单文件上限 100MB |
| 处理流水线 | 解析、切分、分类（写法 / 证据）、精确去重、向量化、索引入库，后台队列执行 | P0 | 见第八章 |
| 检索 | 关键词与向量混合检索、按类别与文件类型过滤、结果定位到文件与页码或章节 | P0 | 见第九章 |
| 运维 | 数据库与文件备份、恢复、操作审计日志、局域网监听配置 | P0 | 见第十二章 |
| 文件 | 扫描件与图片文字识别 | P1（第 3 周） | 本版只把扫描件标记为「待识别」，接口预留 |
| 文件 | Word 97-2003（.doc）与表格文件解析 | P2 | 本版仅保存原件 |
| 台账 | 公示链接辅助抓取（中标人、金额、对手报价） | P1（第二版） | 本版只保存链接 |
| 后续 | 字段抽取与一键核对、组件库审核、招标文件解析、匹配、报价测算、本地模型组装 | 第二版起 | 表结构已预留，见附录 B |

### 3.3 验收总标准

1. 12 条种子记录导入后台账列表显示 12 行，金额、日期、结果与 Excel 一致，对手记录 15 条（其中 8 条含报价）全部进入子表。
2. 未登录访问任何页面均跳转到登录页；只读账号不能进入编辑页，也不能导出。
3. 上传一份 100 页以内的文字版 PDF，从上传到状态变为「已索引」不超过 60 秒（主机未运行其他大模型时）。
4. 检索结果每条都能显示来源文件与页码（PDF）或章节路径（Word），点击可打开原文。
5. 备份文件可在新目录中完整恢复，恢复后登录、台账、检索均可用。

## 四、技术选型与工程约定

### 4.1 选型锁定

**表 4-1 技术选型**

| 组件 | 选型与版本 | 用途 | 状态 |
|---|---|---|---|
| 运行时 | Python 3.12.x | 服务端与处理流水线 | [已核实] 与业务方现有项目一致 |
| Web 框架 | fastapi==0.115.6，uvicorn[standard]==0.34.0，python-multipart==0.0.20 | 服务与表单上传 | [已核实] 与业务方现有服务端版本一致，避免版本漂移 |
| 页面 | Jinja2==3.1.5 服务端渲染，原生 JavaScript 少量用于轮询与预览 | 全部页面 | [未实测] 版本号在 M1 锁定 |
| 数据库 | SQLite（WAL 模式），Python 标准库 sqlite3 | 全部结构化数据 | [已核实] 标准库自带 |
| 向量索引 | sqlite-vec==0.1.6（vec0 虚拟表） | 片段向量存储与相似度查询 | [未实测] Apple Silicon 安装与加载须在 M0 验证；备选见 4.2 |
| 全文索引 | SQLite FTS5（unicode61 分词器），入库前用 jieba==0.42.1 预分词 | 关键词检索 | [未实测] M0 验证中文查询效果 |
| 嵌入模型 | 通过 Ollama 调用 bge-m3（1024 维），接口 http://127.0.0.1:11434/api/embed | 片段与查询向量化 | [未实测] M0 验证返回格式、维度与耗时 |
| 生成模型（第二版启用） | 通过 Ollama 调用 qwen3:8b（主机内存 16GB） | 标书组装、模糊字段抽取；第一版不加载 | [未实测] 模型名称在 Mac 上用 ollama pull 确认；换更大模型须先升级内存 |
| PDF 解析 | pymupdf==1.25.3 | 文字层提取、页码、字号 | [未实测] |
| Word 解析 | python-docx==1.1.2 | 段落、标题样式、表格读取 | [未实测] |
| Excel | openpyxl==3.1.5 | 台账导入导出 | [已核实] 已用于生成台账模板 |
| 密码哈希 | 标准库 hashlib.pbkdf2_hmac（SHA-256，迭代 600000 次，16 字节随机盐） | 账号密码 | [已核实] 标准库自带 |
| 测试 | pytest==8.3.4 | 单元测试与验收脚本 | [未实测] |

### 4.2 备选方案

**表 4-2 未实测项的备选方案**

| 项目 | 首选 | 备选（首选验证不通过时） |
|---|---|---|
| 向量索引 | sqlite-vec：向量与业务数据同库，备份一个文件 | faiss-cpu：向量单独存为索引文件，备份时随数据库一起复制 |
| 嵌入模型 | Ollama + bge-m3：无需安装 PyTorch，与后续生成模型同一运行时 | sentence-transformers + bge-small-zh-v1.5（512 维，CPU 可跑），需额外安装 PyTorch |
| 中文全文检索 | jieba 预分词 + FTS5 unicode61 | FTS5 trigram 分词器（要求查询词不少于 3 个字） |

嵌入模型经 Ollama 运行而不是在 Python 进程内加载，是为了避免安装 PyTorch，并让嵌入与后续的生成模型共用一个运行时。嵌入模型名称与维度写入配置表 settings，首次建索引后不得更改维度；如需更换模型，必须重建向量表。

### 4.3 工程约定

1. **目录结构**：按附录 A 的约定组织代码，路由按模块拆分到 app/routers/，处理流水线放在 app/processing/。
2. **配置**：全部运行参数通过环境变量或 .env 读取（KB_HOST、KB_PORT、KB_DATA_DIR、OLLAMA_URL、EMBED_MODEL、EMBED_DIM），代码中不写死路径与地址。
3. **网络边界**：平台运行期只允许访问 127.0.0.1:11434（Ollama），不得发起任何其他外部网络请求；测试中用假的嵌入服务替代。
4. **数据落盘**：数据库、上传文件、备份全部位于 KB_DATA_DIR 下，该目录不进入代码仓库。
5. **格式只增不改**：本文档锁定的表名、列名、接口路径与返回字段，后续版本只能新增，不得改名或改含义。
6. **完成定义**：每个功能须附带 pytest 测试；提交说明写明验证了什么、哪些 [未实测] 项已转为 [已核实]。
7. **与现有仓库的关系**：本平台是独立项目，不放进脱敏软件仓库；可以借鉴其服务端代码风格，但不复用其基于请求头的.admin 令牌鉴权方式（浏览器多人登录需要 cookie 会话）。

## 五、数据模型

以下为第一版建表语句的权威定义。列类型按 SQLite 写法；所有表均含 created_at、updated_at（文本，ISO 8601）时在此省略不重复列出，实现时统一加上。

### 5.1 账号、会话与审计

```sql
CREATE TABLE users (
  id            INTEGER PRIMARY KEY,
  username      TEXT NOT NULL UNIQUE,          -- 登录名，小写字母与数字
  display_name  TEXT NOT NULL,
  password_hash BLOB NOT NULL,                 -- pbkdf2_hmac 输出 32 字节
  salt          BLOB NOT NULL,                 -- 16 字节随机盐
  role          TEXT NOT NULL CHECK (role IN ('admin','bidder','viewer')),
  is_active     INTEGER NOT NULL DEFAULT 1,    -- 0 为停用，停用后会话立即失效
  last_login_at TEXT
);
CREATE TABLE sessions (
  token         TEXT PRIMARY KEY,              -- 32 字节随机数的十六进制
  user_id       INTEGER NOT NULL REFERENCES users(id),
  csrf_token    TEXT NOT NULL,
  created_at    TEXT NOT NULL, expires_at TEXT NOT NULL,   -- 绝对时长 12 小时
  last_seen_at  TEXT NOT NULL                              -- 空闲超过 2 小时失效
);
CREATE TABLE audit_log (
  id INTEGER PRIMARY KEY, user_id INTEGER, action TEXT NOT NULL,
  object_type TEXT, object_id INTEGER, detail TEXT, created_at TEXT NOT NULL
);
```

### 5.2 台账

bids 的列与《投标决策台账模板.xlsx》的列一一对应（映射见第十章）。对手报价不在 bids 内占列，而是放入子表 bid_competitors，这样对手数量不受限制，页面仍按 1 至 3 行展示。

```sql
CREATE TABLE bids (
  id INTEGER PRIMARY KEY,
  project_name TEXT NOT NULL,                  -- 项目名称*
  year INTEGER NOT NULL,                       -- 招标年份*
  industry TEXT, region TEXT, purchaser TEXT,
  procurement_method TEXT,                     -- 公开招标/邀请招标/竞争性磋商/竞争性谈判/询比/询价/比选/单一来源/其他
  notice_date TEXT, deadline_date TEXT,        -- ISO 日期 YYYY-MM-DD；仅有年月时写 YYYY-MM
  budget_amount REAL, control_price REAL,      -- 元
  service_summary TEXT, service_period TEXT,
  price_formula TEXT, scoring_summary TEXT, qualification_summary TEXT,
  our_price REAL,                              -- 我方报价*；据实结算等无固定金额时为空
  win_price REAL,                              -- 中标价
  price_note TEXT,                             -- 报价说明
  tech_score REAL, business_score REAL, price_score REAL, total_score REAL,
  rank INTEGER,
  result TEXT NOT NULL CHECK (result IN ('win','lose','void','pending')),  -- 中标/未中标/废标/待定
  lose_reason TEXT, disqualify_reason TEXT,
  actual_cost REAL, gross_profit REAL,
  customer_feedback TEXT, review_note TEXT,
  tender_file_path TEXT, bid_file_path TEXT, clarification_file_path TEXT, contract_file_path TEXT,
  notice_url TEXT,
  data_source TEXT CHECK (data_source IN ('public','internal')),  -- 公开公告/公司记录
  created_by INTEGER REFERENCES users(id), updated_by INTEGER REFERENCES users(id)
);
CREATE INDEX idx_bids_year_result ON bids(year, result);
CREATE INDEX idx_bids_name_year ON bids(project_name, year);       -- 导入去重键
CREATE UNIQUE INDEX idx_bids_notice_url ON bids(notice_url) WHERE notice_url <> '';
CREATE TABLE bid_competitors (
  id INTEGER PRIMARY KEY, bid_id INTEGER NOT NULL REFERENCES bids(id) ON DELETE CASCADE,
  sort_order INTEGER NOT NULL,                -- 1..n
  name TEXT NOT NULL, price REAL, score REAL,
  UNIQUE (bid_id, sort_order)
);
```

报价相对中标价偏差不单独存储，查询时计算：our_price 与 win_price 均为数字且 win_price 大于 0 时，偏差 = (our_price − win_price) / win_price，保留一位小数百分比；否则返回空。

### 5.3 评分卡

```sql
CREATE TABLE scorecards (
  id INTEGER PRIMARY KEY,
  project_name TEXT NOT NULL,
  bid_id INTEGER REFERENCES bids(id),          -- 可为空，评估阶段尚未建台账时可先不关联
  eligibility_status TEXT CHECK (eligibility_status IN ('pass','fail','clarify','alternative','consortium','')),
  note TEXT,
  threshold_go REAL NOT NULL DEFAULT 7,        -- 建议投标 ≥
  threshold_caution REAL NOT NULL DEFAULT 5,   -- 谨慎投标 ≥
  created_by INTEGER REFERENCES users(id)
);
CREATE TABLE scorecard_items (
  id INTEGER PRIMARY KEY, scorecard_id INTEGER NOT NULL REFERENCES scorecards(id) ON DELETE CASCADE,
  sort_order INTEGER NOT NULL, dimension TEXT NOT NULL,
  weight REAL NOT NULL,                        -- 0..1，创建时默认 0.2/0.2/0.2/0.2/0.1/0.1
  score REAL,                                  -- 0..10，可空
  evidence_ref TEXT,                           -- 证据位置：文件名 + 页码或章节
  tip TEXT,
  UNIQUE (scorecard_id, sort_order)
);
```

加权得分 = Σ(weight × score)，仅对 score 非空的项求和；建议规则：总分大于 0 且不低于 threshold_go 为「建议投标」，不低于 threshold_caution 为「谨慎投标」，否则「放弃投标」；所有 score 为空时显示「待评分」。资格判断为 fail 时页面提示「资格不满足，评分结果仅供参考」。

### 5.4 文件、片段与向量

```sql
CREATE TABLE files (
  id INTEGER PRIMARY KEY,
  original_name TEXT NOT NULL, stored_name TEXT NOT NULL,   -- stored_name 为随机文件名，防路径穿越
  ext TEXT NOT NULL,                            -- pdf / docx / 其他
  doc_type TEXT NOT NULL CHECK (doc_type IN ('tender','bid','contract','certificate','other')),
  size_bytes INTEGER NOT NULL, sha256 TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('uploaded','queued','parsing','chunking','embedding','indexed','needs_ocr','failed')),
  error_msg TEXT,
  pages_total INTEGER, pages_done INTEGER,
  chunks_total INTEGER, chunks_indexed INTEGER, chunks_evidence INTEGER, chunks_duplicate INTEGER,
  uploaded_by INTEGER REFERENCES users(id), processed_at TEXT
);
CREATE TABLE file_chunks (
  id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
  seq INTEGER NOT NULL,                        -- 文件内顺序，从 1 开始
  category TEXT NOT NULL CHECK (category IN ('content','evidence')),
  heading_path TEXT,                           -- 章节路径，以「 / 」连接，如 第三章 服务方案 / 3.2 人员配置
  page_no INTEGER,                             -- PDF 页码（从 1 起）；Word 为空
  para_start INTEGER, para_end INTEGER,        -- 段落序号
  text TEXT NOT NULL, text_seg TEXT NOT NULL,  -- 原文；text_seg 为 jieba 分词后以空格连接
  char_count INTEGER NOT NULL, content_hash TEXT NOT NULL,   -- 归一化空白后的 SHA-1
  dup_of INTEGER REFERENCES file_chunks(id),   -- 非空表示与已索引片段完全重复，不再向量化
  UNIQUE (file_id, seq)
);
CREATE INDEX idx_chunks_hash ON file_chunks(content_hash);
CREATE VIRTUAL TABLE file_chunks_fts USING fts5(text_seg, content='file_chunks', content_rowid='id', tokenize='unicode61');
CREATE VIRTUAL TABLE vec_chunks USING vec0(chunk_id INTEGER PRIMARY KEY, embedding FLOAT[1024]);
```

vec_chunks 的维度 1024 来自 EMBED_DIM，必须在首次建库时与嵌入模型一致；写入 vec_chunks 的 chunk_id 必须满足 category = 'content' 且 dup_of 为空。

### 5.5 任务队列与配置

```sql
CREATE TABLE jobs (
  id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
  status TEXT NOT NULL CHECK (status IN ('queued','running','done','failed')),
  attempts INTEGER NOT NULL DEFAULT 0, error TEXT, started_at TEXT, finished_at TEXT
);
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
-- 首次启动写入：embed_model=bge-m3，embed_dim=1024，max_upload_mb=100，chunk_min_chars=400，chunk_max_chars=700
```

服务启动时把状态为 running 的任务重置为 queued，避免异常退出后任务卡死；处理线程按 id 顺序逐个执行任务。

## 六、页面规格

页面统一使用服务端渲染：顶部导航（台账、评分卡、文件、检索；管理员额外显示「管理」）、右上角显示当前用户与角色、退出按钮。所有表单含隐藏的 csrf_token 字段。下表只列页面特有的区域与元素。

### 6.1 登录页 /login

**表 6-1 登录页**

| 元素 | 规格 |
|---|---|
| 用户名 | 文本框，必填，最长 32 字符 |
| 密码 | 密码框，必填 |
| 登录按钮 | 提交 POST /login；成功写入 audit_log（login）并跳转首页；失败在表单上方显示「用户名或密码错误」，不区分账号停用与密码错误以外的细节 |
| 访问控制 | 已登录用户访问 /login 直接跳转首页 |

### 6.2 首页 /

**表 6-2 首页**

| 区域 | 内容 |
|---|---|
| 统计条 | 本年投标数、中标数、中标率；文件总数、处理中数量、索引片段数 |
| 最近台账 | 最近更新的 5 条台账：项目名称（链接）、年份、结果、我方报价 |
| 处理任务 | 最近 5 条文件处理任务：文件名、状态、进度（pages_done / pages_total 或 chunks_indexed / chunks_total） |
| 快捷入口 | 新建台账、新建评分卡、上传文件、去检索 |

### 6.3 台账列表 /bids

**表 6-3 台账列表**

| 元素 | 规格 |
|---|---|
| 筛选条 | 年份（下拉）、结果（下拉：全部 / 中标 / 未中标 / 废标 / 待定）、数据来源（下拉）、关键词（匹配项目名称或采购人）；筛选条件写入 URL 参数，刷新不丢失 |
| 列表 | 列：序号、项目名称、年份、采购人、采购方式、我方报价、中标价、报价相对中标价偏差、结果、排名、数据来源、更新时间；项目名称链接到详情页 |
| 排序与分页 | 默认按公告日期倒序，每页 50 条，底部上一页 / 下一页 |
| 操作按钮 | 「新建台账」；「导入 Excel」；「导出 Excel」（仅管理员与投标专员可见） |
| 行标记 | 结果为废标的行底色标红；数据来源为公开公告的行浅色底纹 |

### 6.4 台账新建与编辑 /bids/new、/bids/{id}

**表 6-4 台单编辑页**

| 区域 | 元素与行为 |
|---|---|
| 分组展示 | 按模板的五组分区显示：基本信息、规模与要求、报价与得分、结果与复盘、关联文件；必填项（项目名称、招标年份、我方报价、是否中标）标红星。我方报价允许为空，为空时须填写报价说明 |
| 输入类型 | 采购方式、结果、数据来源为下拉；日期为日期控件（允许只填年月）；金额为数字输入，显示时千分位；公示链接为网址输入，保存时补全 https:// 前缀 |
| 对手报价 | 默认显示 3 行（对手名称、报价、得分），可点「增加一行」；保存为 bid_competitors，按 sort_order 排序 |
| 偏差显示 | 我方报价与中标价都有值时，页面即时显示偏差百分比 |
| 保存 | POST 提交后 303 跳转回详情页；校验失败回到表单并保留已填内容，错误显示在对应字段下方 |
| 删除 | 仅管理员可见「删除」按钮，点击后弹出确认，删除同时删除对手子表记录并写审计日志 |
| 关联文件 | 「关联文件」下拉列出 files 表中的文件（显示文件名与类型），选中后把文件名写入对应的路径列 |

### 6.5 台账导入 /bids/import

**表 6-5 导入页**

| 元素 | 规格 |
|---|---|
| 文件 | 只接受 .xlsx；按第十章规则解析 |
| 重复处理 | 单选：更新已存在的记录（默认）/ 跳过已存在的记录。存在与否的判定键：公示链接非空时按公示链接，否则按项目名称 + 招标年份 |
| 预览 | 上传后先显示预览：将新增 N 条、更新 N 条、跳过 N 条，并列出无法解析的行号与原因；用户确认后才写入 |
| 结果 | 写入后显示新增、更新、跳过、失败的条数；失败行可下载为 CSV |

### 6.6 评分卡 /scorecards、/scorecards/new、/scorecards/{id}

**表 6-6 评分卡页**

| 区域 | 元素与行为 |
|---|---|
| 基本信息 | 评估项目名称（必填）、关联台账（可选下拉）、资格判断（下拉：通过 / 不满足 / 待澄清 / 可替代 / 可联合体） |
| 评分表 | 六行固定维度，列：维度、权重（百分比输入，合计须为 100%）、得分（0 至 10，可空）、加权得分（自动）、评估要点（默认文案，可改）、证据位置（文本） |
| 合计与建议 | 自动显示加权总分与建议（建议投标 / 谨慎投标 / 放弃投标 / 待评分）；阈值可在页面右上角修改并随评分卡保存 |
| 列表页 | 列：评估项目、资格判断、总分、建议、更新时间；只读角色可查看不可编辑 |

### 6.7 文件列表与上传 /files

**表 6-7 文件页**

| 区域 | 元素与行为 |
|---|---|
| 上传 | 文件选择（可多选）+ 文件类型下拉（招标文件 / 投标文件 / 合同 / 证书 / 其他）+ 上传按钮；前端校验扩展名与大小；每个文件单独请求 POST /api/files |
| 列表 | 列：文件名、类型、大小、状态、进度、片段数（索引 / 证据 / 重复）、上传人、上传时间 |
| 状态显示 | uploaded 待处理、queued 排队中、parsing 解析中、chunking 切分中、embedding 向量化中、indexed 已索引、needs_ocr 待识别（扫描件）、failed 失败（鼠标悬停显示原因） |
| 进度刷新 | 列表中存在非终态文件时，每 2 秒调用 GET /api/files?ids= 刷新状态与进度，全部进入终态后停止 |
| 操作 | 查看（进入详情页）、重新处理（uploaded 至 embedding 及 failed 状态可用）、删除（上传者或管理员；删除文件同时删除其片段与向量） |

### 6.8 文件详情 /files/{id}

**表 6-8 文件详情页**

| 区域 | 元素与行为 |
|---|---|
| 基本信息 | 文件名、类型、大小、状态、进度、各阶段计数、错误信息 |
| 原文查看 | PDF：内嵌浏览器阅读器，地址 /files/{id}/pdf，支持 #page=页码 直接定位；Word：本版不转换 PDF，显示「原文预览暂不支持 Word」 |
| 片段列表 | 按顺序列出片段：序号、类别、章节路径、页码、正文前 80 字（点击展开全文）；类别为证据的片段灰显；重复片段标记「与第 N 号片段重复」 |
| 定位 | 点击片段的页码，阅读器跳转到该页 |

### 6.9 检索 /search

**表 6-9 检索页**

| 区域 | 元素与行为 |
|---|---|
| 查询区 | 搜索框（必填，2 至 200 字）；过滤：文件类型（多选）、年份；类别默认只搜写法类内容，可勾选「包含证据类片段」 |
| 结果列表 | 每条显示：片段正文（命中词高亮，最多 200 字）、来源文件名（链接）、章节路径、页码、相似度；每页 20 条 |
| 定位 | 点击页码或文件名在新标签页打开文件详情并跳到对应页 |
| 空结果 | 显示「未找到相关内容」并给出建议：缩短关键词、去掉过滤条件 |
| 不可用 | 嵌入服务未启动时提示「语义检索暂不可用，当前仅显示关键词结果」 |

### 6.10 管理 /admin/users（仅管理员）

**表 6-10 用户管理页**

| 元素 | 行为 |
|---|---|
| 用户列表 | 列：用户名、姓名、角色、状态（启用 / 停用）、最近登录 |
| 新建用户 | 用户名、姓名、角色、初始密码（至少 8 位，含字母与数字）；创建后页面显示一次初始密码 |
| 编辑 | 修改姓名与角色；重置密码（生成新初始密码并显示一次） |
| 停用 | 停用后该用户所有会话立即失效，历史记录保留 |

## 七、接口契约

页面表单以 HTML 形式提交到与页面相同的路径，成功后 303 重定向；以下 JSON 接口供上传轮询、导入导出、检索与后续版本调用。除登录外，所有接口要求有效会话，所有会改变数据的请求须带 CSRF 令牌（表单字段 csrf_token 或请求头 X-CSRF-Token）。

### 7.1 接口清单

**表 7-1 JSON 接口**

| 方法与路径 | 权限 | 请求 | 响应（JSON） |
|---|---|---|---|
| POST /api/auth/login | 公开 | {username, password} | {ok:true, user:{id, username, display_name, role}}；设置 cookie kb_session（HttpOnly，SameSite=Strict） |
| POST /api/auth/logout | 登录 | 无 | {ok:true}；删除会话 |
| GET /api/auth/me | 登录 | 无 | {user:{...}, csrf_token} |
| GET /api/bids | 登录 | 查询参数 year、result、data_source、q、page、page_size | {total, page, page_size, items:[Bid]} |
| GET /api/bids/{id} | 登录 | 无 | Bid（含 competitors 数组与 deviation） |
| POST /api/bids | 投标专员、管理员 | Bid（不含 id） | 201 {id}；422 时 {error:{code, fields}} |
| PUT /api/bids/{id} | 投标专员、管理员 | Bid | {ok:true} |
| DELETE /api/bids/{id} | 管理员 | 无 | {ok:true} |
| POST /api/bids/import | 投标专员、管理员 | multipart：file（.xlsx）、mode（upsert \| skip）、confirm（true 时写入，否则只预览） | {preview:true, insert, update, skip, errors:[{row, reason}]}；confirm=true 时 {inserted, updated, skipped, failed} |
| GET /api/bids/export.xlsx | 投标专员、管理员 | 同列表筛选参数 | xlsx 文件流，格式同模板 |
| GET /api/scorecards | 登录 | 无 | {items:[Scorecard 摘要]} |
| GET /api/scorecards/{id} | 登录 | 无 | Scorecard（含 items、total、decision） |
| POST /api/scorecards | 投标专员、管理员 | Scorecard | 201 {id} |
| PUT /api/scorecards/{id} | 投标专员、管理员 | Scorecard | {ok:true} |
| POST /api/files | 投标专员、管理员 | multipart：file、doc_type | 201 {id, status:'uploaded'}；超过 100MB 返回 413 |
| GET /api/files | 登录 | ids（逗号分隔，可选）、status、doc_type | {items:[File]} |
| GET /api/files/{id} | 登录 | 无 | File（含 counts） |
| GET /api/files/{id}/status | 登录 | 无 | {id, status, pages_done, pages_total, chunks_indexed, chunks_total, error_msg} |
| POST /api/files/{id}/reprocess | 投标专员、管理员 | 无 | {ok:true, job_id}；删除旧片段与向量后重新排队 |
| DELETE /api/files/{id} | 上传者、管理员 | 无 | {ok:true} |
| GET /files/{id}/raw | 登录 | 无 | 原文件下载（Content-Disposition: attachment） |
| GET /files/{id}/pdf | 登录 | 无 | PDF 原文件内联显示；非 PDF 返回 404 |
| GET /api/search | 登录 | q、doc_type（逗号分隔）、year、include_evidence（0\|1）、k（默认 20） | {mode:'hybrid'\|'keyword', items:[{chunk_id, text, snippet, file_id, file_name, doc_type, heading_path, page_no, score}]} |
| GET /api/users | 管理员 | 无 | {items:[User]}（不含密码字段） |
| POST /api/users | 管理员 | {username, display_name, role, password} | 201 {id} |
| PUT /api/users/{id} | 管理员 | {display_name?, role?, is_active?, password?} | {ok:true} |
| GET /api/audit | 管理员 | user_id、action、page | {total, items:[Audit]} |

### 7.2 对象字段

Bid 对象的字段名与 5.2 节 bids 列名完全一致，另有 competitors（数组，元素含 sort_order、name、price、score）与 deviation（数字或 null）。Scorecard 对象字段与 5.3 节一致，另有 total 与 decision。File 对象字段与 5.4 节 files 列名一致，另含 uploaded_by_name。

### 7.3 错误码

**表 7-2 错误码**

| HTTP | code | 含义 | 页面行为 |
|---|---|---|---|
| 401 | unauthenticated | 未登录或会话失效 | 页面请求 302 到 /login；JSON 请求返回 401 |
| 403 | forbidden | 角色无权限 | 显示「无权限」页面 |
| 403 | csrf_invalid | CSRF 令牌缺失或不匹配 | 提示刷新页面后重试 |
| 404 | not_found | 对象不存在或不属于当前租户 | 显示「未找到」 |
| 409 | duplicate | 导入时以 skip 模式遇到重复记录 | 计入 skipped，不报错 |
| 413 | file_too_large | 超过 100MB | 提示文件过大 |
| 415 | unsupported_type | 扩展名不支持 | 提示允许的类型 |
| 422 | validation_failed | 字段校验失败 | 回到表单，字段下方显示原因 |
| 503 | embed_unavailable | 嵌入服务不可达 | 检索退化为关键词模式；处理任务标记 failed，error_msg 说明原因 |

## 八、文件处理流水线

### 8.1 状态机

文件状态按以下顺序流转，任何一步失败进入 failed 并记录 error_msg；扫描件在解析阶段被识别后进入 needs_ocr，不继续处理。

```text
uploaded → queued → parsing → chunking → embedding → indexed
                   │           │           │
                   └─ needs_ocr (PDF 无文字层)     └─ failed (任一步骤异常)
```

### 8.2 解析规则

**表 8-1 解析规则**

| 文件类型 | 处理方式 | 坐标记录 |
|---|---|---|
| PDF（有文字层） | 用 pymupdf 逐页读取文字块；若全文可提取字符数少于每页 20 个字符，判定为扫描件，状态置为 needs_ocr | 页码 page_no 从 1 起；同页内按阅读顺序编号段落 |
| PDF（扫描件） | 本版不做文字识别，保留原件并提示「待识别，将在后续版本处理」 | 无 |
| DOCX | 用 python-docx 读取段落；样式名为 Heading 1 至 Heading 3 或「标题 1 至 3」的段落视为标题；表格每行转为「单元格 1 \| 单元格 2」形式的一行文本 | page_no 为空；记录段落序号 para_start、para_end |
| 其他（doc、xls、图片等） | 只保存原件，状态直接置为 indexed 但片段数为 0，页面注明「本版不解析此类型」 | 无 |

### 8.3 标题识别与切分

1. **PDF 标题识别 [未实测**]：统计全文正文的中位字号；某文字块字号不小于中位字号 的 1.2 倍，且长度不超过 40 字、不以句号结尾，视为标题；或文字块匹配正则 ^第[一二三四五六七八九十百\d]+[章节条部分编] 或 ^\d+(\.\d+){0,3}\s+\S，也视为标题。验证方法：用测试 PDF 比对自动识别的标题与人工标注的标题，漏识别超过 20% 时调整阈值。
2. **章节路径**：按标题层级维护栈，得到从一级标题到当前标题的路径，用「 / 」连接写入 heading_path；切分后的片段正文不包含标题本身，向量化时在正文前拼接章节路径。
3. **切分规则**：从上一个标题之后开始累计段落，达到 400 字即切出；单个段落超过 700 字时按句号切为多段；标题变化时立即切出当前片段；不足 100 字的片段与下一片段合并，无法合并的舍弃。
4. **分类规则**：章节路径或片段开头 50 字命中以下任一关键词的片段标记为 evidence：资格、资质、证照、证书、营业执照、财务报告、审计报告、报价表、开标一览表、法定代表、身份证明、社保；其余为 content。关键词列表存入 settings，可在后台调整。
5. **分词与哈希**：text_seg 为 jieba 分词后以空格连接的结果；content_hash 为去掉全部空白字符后计算的 SHA-1。

### 8.4 去重与向量化

1. **精确去重**：插入片段前按 content_hash 查询已存在的 content 类片段；命中时把新片段的 dup_of 指向已有片段，不重复向量化；evidence 类片段不参与去重。
2. **向量化**：对 content 且 dup_of 为空的片段，把「章节路径 + 换行 + 正文」送入嵌入接口，每批 16 条；返回向量写入 vec_chunks，同步更新 files.chunks_indexed。
3. **嵌入接口**：POST {OLLAMA_URL}/api/embed，请求体 {model: EMBED_MODEL, input: [文本数组]}，响应 embeddings 为二维数组；维度必须等于 EMBED_DIM，不等时任务失败并提示配置错误。[未实测]
4. **原子性**：单个文件的全部片段与向量在同一事务中提交；中途失败则回滚该文件本次写入的片段，文件状态置为 failed。
5. **重新处理**：先删除该文件的全部片段、全文索引项与向量，再新建任务。

### 8.5 进度与性能预算

**表 8-2 性能预算（100 页文字版 PDF，约 200 个片段）**

| 环节 | 预算 |
|---|---|
| 解析 | 5 秒以内 |
| 切分与写库 | 3 秒以内 |
| 向量化（bge-m3，Apple Silicon，仅 CPU 或 GPU 由 Ollama 决定） | 40 秒以内 |
| 合计（上传到 indexed） | 60 秒以内 |
| 内存占用（平台进程，不含 Ollama） | 500MB 以内 |

## 九、检索规则

1. **关键词检索**：查询词经 jieba 分词后以空格连接，在 file_chunks_fts 上执行 MATCH，按 bm25 排序取前 50 条。
2. **向量检索**：查询词经同一嵌入接口得到向量，在 vec_chunks 上执行 MATCH，按距离升序取前 50 条。[未实测]
3. **融合**：对两个结果列表按倒数排名融合：每个片段得分 = Σ 1 / (60 + 名次)，按得分倒序取前 k 条（默认 20）；两路都没有结果时返回空。
4. **过滤**：doc_type 与 year 在融合前用于限定文件范围；include_evidence 为 0 时只返回 content 类片段；dup_of 非空的片段不单独出现，而是在其指向的片段上显示「另见于 N 份文件」。
5. **降级**：嵌入服务不可达时只返回关键词结果，并在响应中标明 mode 为 keyword。
6. **片段摘要**：snippet 取命中词前后各约 100 字，命中词用标记包裹供页面高亮；无命中词（纯向量命中）取正文前 200 字。

向量检索的验收方法：用 10 条真实查询（由业务方提供，例如「驻场人员排班怎么安排」）与对应的目标片段，目标片段出现在前 5 条的比例不低于 8 条；不达标时先调整切分与关键词过滤，再考虑更换嵌入模型。

## 十、Excel 导入导出规则

导入文件须与《投标决策台账模板.xlsx》的「投标决策台账」工作表结构一致：第 1 行为分组名，第 2 行为列名，自第 3 行起为数据，项目名称为空的行忽略。列按列名匹配，不按位置匹配。

**表 10-1 列名映射**

| Excel 列名 | bids 列 | 转换规则 |
|---|---|---|
| 序号 | （忽略） | 导入后按表内顺序重新生成显示序号 |
| 项目名称* | project_name | 去首尾空白；为空则该行报错 |
| 招标年份* | year | 整数；无法解析则报错 |
| 行业 / 地区 / 采购人 / 服务内容摘要 / 服务周期 / 价格分公式 / 评分办法摘要 / 资格要求摘要 | 同名 snake_case 列 | 文本原样 |
| 采购方式 | procurement_method | 须在下拉值内，否则置空并在 errors 中记录 |
| 公告日期 / 投标截止日期 | notice_date / deadline_date | 日期单元格转 YYYY-MM-DD；文本尝试解析，仅有年月写 YYYY-MM |
| 预算金额(元) / 控制价(元) / 我方报价(元)* / 中标价(元) / 实际成本(元) / 最终毛利(元) | budget_amount / control_price / our_price / win_price / actual_cost / gross_profit | 数字；非数字文本（如「据实结算」）置空并要求报价说明非空 |
| 报价说明 / 未中标原因 / 废标或扣分原因 / 客户反馈 / 复盘结论 | price_note / lose_reason / disqualify_reason / customer_feedback / review_note | 文本原样 |
| 对手名称1 / 对手报价1(元) / 对手名称2 / 对手报价2(元) / 对手名称3 / 对手报价3(元) | bid_competitors.name / price | 按序号 1 至 3 写入子表，名称为空的行忽略 |
| 技术分 / 商务分 / 价格分 / 总分 / 排名 | tech_score / business_score / price_score / total_score / rank | 数字 |
| 报价相对中标价偏差 | （忽略） | 公式列，不导入，由平台计算 |
| 是否中标* | result | 中标→win，未中标→lose，废标→void，待定→pending；为空则该行报错 |
| 招标文件路径 / 投标文件路径 / 澄清文件路径 / 合同与验收材料路径 | tender_file_path / bid_file_path / clarification_file_path / contract_file_path | 文本原样 |
| 公示链接 | notice_url | 去首尾空白 |
| 数据来源 | data_source | 公开公告→public，公司记录→internal；为空按 internal |

导出生成与模板相同结构的工作簿：第 1 行分组名合并单元格，第 2 行列名，数据按公告日期倒序；对手 1 至 3 展开为六列；偏差列写入数值并设为百分比格式；只导出当前筛选条件下的记录。

## 十一、权限矩阵与审计

**表 11-1 权限矩阵**

| 操作 | 管理员 | 投标专员 | 只读 |
|---|---|---|---|
| 查看台账、评分卡、文件、检索结果、下载原文件 | 允许 | 允许 | 允许 |
| 新建与编辑台账、评分卡 | 允许 | 允许 | 禁止 |
| 删除台账 | 允许 | 禁止 | 禁止 |
| 导入、导出台账 | 允许 | 允许 | 禁止 |
| 上传文件、重新处理自己上传的文件 | 允许 | 允许 | 禁止 |
| 删除文件 | 允许 | 仅自己上传的 | 禁止 |
| 用户管理、查看审计日志、触发备份 | 允许 | 禁止 | 禁止 |

审计日志记录以下动作：登录成功与失败、台账的新增 / 修改 / 删除 / 导入 / 导出、评分卡的新增与修改、文件的上传 / 删除 / 重新处理、用户的新增 / 修改 / 停用。detail 字段记录变更前后的关键字段（金额、结果）。日志只增不删，管理员可按用户与动作筛选查看。

## 十二、非功能要求

**表 12-1 非功能要求**

| 类别 | 要求 |
|---|---|
| 监听与访问 | 默认监听 0.0.0.0:8000，仅限局域网访问；不配置公网映射；启动日志打印本机局域网访问地址 |
| 并发 | 5 名用户同时使用：页面响应 1 秒以内；检索 1 秒以内（10 万片段以内） |
| 会话 | cookie 名 kb_session，HttpOnly，SameSite=Strict；绝对时长 12 小时，空闲 2 小时；用户被停用或角色变更时会话立即失效 |
| 密码 | 至少 8 位，含字母与数字；pbkdf2_hmac SHA-256，600000 次迭代；数据库与日志中不出现明文密码 |
| 上传安全 | 存储文件名随机生成；按扩展名白名单（pdf、docx、doc、xls、xlsx、png、jpg、jpeg）校验；下载须登录；不执行上传文件中的任何内容 |
| 数据不出本机 | 运行期唯一外部访问为 127.0.0.1:11434；代码中不得出现其他外部地址 |
| 备份 | 提供 make backup：用 SQLite 在线备份接口复制数据库到 KB_DATA_DIR/backups/YYYYMMDD-HHMM/kb.db，并复制 files 目录；默认保留最近 14 份 |
| 恢复 | 提供 make restore BACKUP=目录：停止服务后替换数据库与文件目录；恢复后首页统计与登录正常即为成功（验收项） |
| 日志 | 应用日志按天滚动，保留 30 天；记录请求路径、用户、耗时，不记录请求正文 |
| 可维护性 | 首次启动自动建表；后续版本用版本号迁移脚本，迁移前自动备份 |

## 十三、实施计划与验收清单

按 10 个工作日安排，每个里程碑结束当天由实现方逐项自测并在提交说明中勾选；业务方在 M2、M4、M5 参与验收。

**表 13-1 里程碑与验收清单**

| 里程碑 | 时间 | 交付内容 | 验收项（逐条勾选） |
|---|---|---|---|
| M0 环境验证 | 第 1 天 | 最小验证脚本：加载 sqlite-vec 并写入查询一条 1024 维向量；调用 Ollama 嵌入接口；用测试 PDF 识别标题 | □ sqlite-vec 建表与查询成功，或已切换到备选并记录<br>□ 嵌入接口返回 1024 维，单条耗时记录在案<br>□ 测试 PDF 标题识别率达到 80%，或阈值已调整 |
| M1 骨架与账号 | 第 1–3 天 | 项目结构、配置、建表、登录、会话、CSRF、用户管理、审计日志、备份与恢复命令 | □ 未登录访问任意页面跳转登录页<br>□ 三种角色权限矩阵逐项符合表 11-1<br>□ 停用用户后会话立即失效<br>□ 备份后在新目录恢复成功 |
| M2 台账 | 第 4–6 天 | 台账列表、筛选、新建、编辑、对手子表、偏差计算、导入预览与写入、导出 | □ 导入种子文件后显示 12 条，金额与日期与 Excel 一致，对手 15 条进入子表<br>□ 公告日期为 2026-12-04 的记录偏差为空（据实结算）<br>□ 遵义烟草记录偏差为 -19.0%<br>□ 再次导入（更新模式）不产生重复记录<br>□ 导出文件可被 Excel 打开且行数、金额一致 |
| M3 评分卡 | 第 7 天 | 评分卡新建、打分、阈值、资格四态、建议 | □ 六项权重合计不是 100% 时不能保存<br>□ 得分全为 8 时总分 8.00、建议为「建议投标」<br>□ 资格为「不满足」时页面出现提示 |
| M4 文件与流水线 | 第 8–11 天 | 上传、列表与进度、解析、切分、分类、去重、向量化、重新处理、删除、鉴权下载、详情页 | □ 100 页文字版 PDF 在 60 秒内进入 indexed<br>□ 扫描件进入 needs_ocr 并有提示<br>□ 同一文件上传两次，第二次的片段全部标记为重复且不重复向量化<br>□ 删除文件后片段与向量同步删除<br>□ 未登录访问 /files/{id}/raw 返回 302 |
| M5 检索与收尾 | 第 12–14 天 | 混合检索、过滤、高亮、定位、降级；首页统计；文档；全量回归 | □ 10 条业务查询中目标片段进入前 5 条的不少于 8 条<br>□ 每条结果显示文件名与页码或章节路径，点击可定位<br>□ 停止 Ollama 后检索仍返回关键词结果并标明降级<br>□ 第十四章回归红线全部通过 |

## 十四、回归红线

以下各项一经通过即作为后续版本的回归基线，任何版本不得使其退化。

1. 种子台账 12 条导入后零丢失、零重复，金额与日期逐条一致。
2. 报价相对中标价偏差的计算口径不变：数字相除，否则为空。
3. 未登录不能访问任何页面、接口与原文件；只读角色不能导出。
4. 数据库、日志、备份文件中不存在明文密码。
5. 平台运行期除 127.0.0.1:11434 外无任何外部网络请求。
6. 备份文件可恢复，恢复后登录、台账、检索可用。
7. 删除文件后，其片段、全文索引项与向量全部清除。

## 十五、风险登记

**表 15-1 风险登记（按不确定性从高到低）**

| 风险 | 影响 | 应对 |
|---|---|---|
| sqlite-vec 与 Ollama 嵌入接口在目标 Mac 上未实测 | 向量检索或向量化无法按设计工作 | M0 第一天验证；不通过则按表 4-2 切换备选方案 |
| PDF 标题识别规则对真实标书效果未知 | 切分位置不当，检索结果缺少章节上下文 | 用业务方提供的 3 份测试文档调整阈值；必要时在详情页提供手工指定标题的入口（第二版） |
| 扫描件在本版不能识别 | 证照、合同扫描件只能保存，不能检索内容 | 本版明确标记 needs_ocr；文字识别排在第 3 周，接口已预留 |
| 种子数据来自公开公告，存在录入口径差异 | 报价分析基线偏差 | 导入页提供预览；业务方核对 12 条记录后再作为基线 |
| 主机同时运行平台与 Ollama，内存紧张 | 处理变慢或被系统终止 | 16GB 主机不同时运行生成模型；处理任务串行执行 |
| 多人同时编辑同一条台账 | 后保存者覆盖先保存者的修改 | 本版采用后写覆盖，并在详情页显示最后更新人与时间；冲突提示列入第二版 |

## 十六、待决策清单

**表 16-1 待业务方确认的事项**

| 序号 | 事项 | 默认方案（未回复即按默认执行） |
|---|---|---|
| 1 | 文字识别是否提前到第一版 | 不提前，排在第 3 周 |
| 2 | 会话时长 | 绝对 12 小时、空闲 2 小时 |
| 3 | 服务端口 | 8000 |
| 4 | 台账并发编辑策略 | 后写覆盖并显示最后更新人 |
| 5 | 首页统计口径 | 按招标年份统计本年投标数与中标数 |
| 6 | 初始账号 | 管理员 1 个由业务方指定；投标专员与只读账号由管理员在平台内创建 |

附录 A 给出代码目录约定，附录 B 给出第二版将使用的预留表结构，供实现方在首次建表时一并创建，避免后续迁移。

## 附录 A 代码目录约定

```text
bid-kb-platform/
  app/
    main.py              # FastAPI 实例、启动时建表与启动处理线程
    config.py            # 读取环境变量
    db.py                # 连接、建表、迁移、加载 sqlite-vec
    auth.py              # 密码哈希、会话、CSRF、require_role 依赖
    schema.sql           # 第五章全部建表语句（含附录 B 预留表）
    routers/             # bids.py  scorecards.py  files.py  search.py  users.py  pages.py
    processing/          # parser_pdf.py  parser_docx.py  chunker.py  classifier.py  embedder.py  worker.py
    templates/           # base.html  login.html  index.html  bids/*.html  scorecards/*.html  files/*.html  search.html  admin/*.html
    static/style.css
  tests/                 # test_auth.py  test_import.py  test_chunker.py  test_search.py  test_backup.py
  data/                  # 运行数据（不入库）：kb.db  files/  backups/  seed/
  requirements.txt  Makefile  README.md  .env.example
```

## 附录 B 第二版预留表结构

以下表在第一版首次建表时创建但暂不使用，列名以本节为准，第二版不得改名。

```sql
CREATE TABLE persons (                         -- 人员资质库（一项证书一行）
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, title TEXT, grade TEXT,
  employment TEXT CHECK (employment IN ('active','left','leave')), availability TEXT,
  education TEXT, professional_title TEXT, certificate_name TEXT, certificate_no TEXT,
  certificate_valid_until TEXT, expertise TEXT, projects_roles TEXT,
  labor_relation TEXT, occupancy TEXT, secrecy TEXT, scan_file_id INTEGER REFERENCES files(id), scan_page_no INTEGER
);
CREATE TABLE performances (                    -- 业绩库
  id INTEGER PRIMARY KEY, bid_id INTEGER REFERENCES bids(id), project_name TEXT NOT NULL,
  customer TEXT, amount REAL, service_summary TEXT, start_date TEXT, end_date TEXT,
  acceptance TEXT CHECK (acceptance IN ('accepted','ongoing','pending')), showable INTEGER,
  contract_file_id INTEGER REFERENCES files(id), contract_pages TEXT,
  acceptance_file_id INTEGER REFERENCES files(id), acceptance_pages TEXT
);
CREATE TABLE components (                      -- 方案组件库
  id INTEGER PRIMARY KEY, code TEXT UNIQUE, comp_type TEXT, name TEXT,
  industry TEXT, customer_type TEXT, version TEXT, owner TEXT,
  audit_status TEXT CHECK (audit_status IN ('pending','approved','retired')), secrecy TEXT, summary TEXT,
  source_chunk_id INTEGER REFERENCES file_chunks(id),  -- 来源片段：由它得到来源文件与页码
  source_project TEXT, historical_score REAL
);
CREATE TABLE cost_items (                      -- 报价成本库
  id INTEGER PRIMARY KEY, category TEXT, item TEXT, value REAL, unit TEXT,
  note TEXT, data_source TEXT, updated_on TEXT
);
```

> 注：部分内容可能由AI生成
