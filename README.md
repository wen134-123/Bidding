# 投标知识库平台（第一版 / 已交付）

按《投标知识库平台第一版开发PRD》V1.1 实现的本地内网平台：台账、评分卡、文件处理流水线、混合检索、账号权限、审计与备份。
服务端渲染（Jinja2），数据全部落在本机 `KB_DATA_DIR`，运行期唯一外部访问是 `127.0.0.1:11434`（Ollama）。

## 1. 环境要求

- macOS（Apple Silicon），内存 16GB 及以上
- Python 3.12
- Ollama + 嵌入模型 bge-m3（语义检索与向量化需要）
  - 下载地址：<https://ollama.com/download/mac>
  - 或 Homebrew：`brew install ollama`
  - 启动与拉取模型：
    ```bash
    ollama serve          # 保持运行（或 brew services start ollama）
    ollama pull bge-m3    # 约 1.2GB
    ```

未安装 Ollama 时平台仍可用：台账、评分卡、文件上传、关键词检索正常，但**含写法类内容的文件会在向量化阶段失败**，检索自动降级为关键词模式并在页面提示。

## 2. 安装与启动

```bash
cd bid-kb-platform
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env          # 可选，按需修改端口/数据目录
.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

首次启动会自动建表并创建管理员账号，**初始密码只打印一次到控制台**（默认用户名 `admin`）。
如需固定初始密码，可在首次启动前设置环境变量 `KB_ADMIN_PASSWORD`。

浏览器访问：

- 本机：<http://127.0.0.1:8000/>
- 局域网：启动日志会打印 `http://<本机局域网IP>:8000/`

导入种子台账（可选，也可在页面「台账 → 导入 Excel」操作）：

```bash
.venv/bin/python scripts/import_seed.py
```

## 3. 常用命令

| 命令 | 作用 |
|---|---|
| `make run` | 启动服务（0.0.0.0:8000） |
| `make dev` | 本地开发模式（127.0.0.1，自动重载） |
| `make test` | 运行 pytest 全套测试 |
| `make verify` | M0 环境验证（sqlite-vec / FTS5+jieba / PDF 标题识别 / Ollama 嵌入） |
| `make backup` | 在线备份数据库与文件目录，保留最近 14 份 |
| `make restore BACKUP=data/backups/20261215-1030` | 停止服务后恢复 |
| `make seed-import` | 导入 `data/seed/投标决策台账模板.xlsx` |

## 4. 目录与数据

```text
app/            服务端代码（main / config / db / auth / web / search / importer / backup）
app/routers/    页面与接口路由（pages auth bids scorecards files search users）
app/processing/ 解析、切分、分类、嵌入、后台任务线程
app/templates/  Jinja2 模板；app/static/style.css
tests/          pytest 用例（auth / import / chunker / search / scorecards / backup）
data/           运行数据（不入库）：kb.db、files/、backups/、logs/、tmp/、seed/
scripts/        M0 验证、备份、恢复、种子导入
```

备份内容：`data/backups/YYYYMMDD-HHMM/kb.db` + `files/`，恢复后登录、台账、检索均可用（见测试 `test_backup.py`）。

## 5. 权限与会话

- 角色：管理员 `admin` / 投标专员 `bidder` / 只读 `viewer`，权限矩阵按 PRD 表 11-1。
- 会话 cookie `kb_session`，HttpOnly + SameSite=Strict，绝对 12 小时、空闲 2 小时。
- 用户被停用、角色变更或重置密码时，其所有会话立即失效。
- 所有写操作需要 CSRF 令牌：页面表单字段 `csrf_token`，JSON 接口请求头 `X-CSRF-Token`。
- 密码：pbkdf2_hmac SHA-256，600000 次迭代，16 字节随机盐；库与日志不存明文。

## 6. 实现口径说明（与 PRD 的对应与补充）

1. **PDF 标题识别**：字号 ≥ 全文正文中位字号 1.2 倍且 ≤40 字、不以句号结尾，或匹配 `^第X章/节`、`^1.2.3 标题`。标题层级决定章节路径，正文不包含标题。
2. **切分**：累计 ≥400 字切出，单段 >700 字按句号拆；标题变化立即切出；<100 字的片段并入相邻片段，无相邻片段的舍弃。
3. **分类**：章节路径或正文前 50 字命中 `settings.evidence_keywords` 的片段标为 evidence，不向量化；其余 content 参与向量化与混合检索。
4. **去重**：content 片段按去空白后的 SHA-1 精确去重，命中时写 `dup_of` 不重复向量化；检索结果上显示「另见于 N 份文件」。
5. **原子性**：解析、切分、嵌入在内存中完成，片段与向量在同一事务写入；中途失败回滚并置 `failed`。
6. **检索融合**：关键词（FTS5，jieba 预分词，bm25 取前 50）与向量（vec0 KNN 取前 200 后按过滤条件裁剪）按 `1/(60+排名)` 融合取前 k 条。
7. **检索「年份」过滤**：`files` 表没有业务年份列（PRD 5.4），按**文件上传年份**过滤，页面已注明。
8. **嵌入服务不可用**：处理任务置 `failed` 并在 `error_msg` 写明原因；检索降级关键词模式并在响应中标 `mode=keyword`。
9. **关联文件**：台账编辑页的四个文件路径列提供可输入的下拉候选（datalist，列出文件名与类型），选中后把文件名写入路径列。
10. **我方报价为空**：手动新建/编辑时必须填写报价说明；Excel 导入时若两者都为空只提示、不阻断（种子数据第 5 行属于此情况，验收要求 12 条全部入库）。
11. **扫描件**：PDF 全文平均每页字符数 <20 判定为扫描件，置 `needs_ocr`，整页 OCR 不在本版范围。
12. **其它类型**（doc/xls/图片）：只保存原件，状态直接 `indexed`、片段数为 0，页面注明本版不解析。
13. **内嵌图片 OCR**：DOCX 读 `word/media/`、PDF 按页取图，长边缩放至 1200 后用 macOS Vision 本地识别（`tools/kbocr.swift`，无第三方依赖、不联网）。识别文本归为 evidence 片段（默认不参与检索），原图与缩略图存于 `data/images/{file_id}/`，详情页可查看。图片与 OCR 失败不影响文字层索引。
14. **待业务方确认项**（PRD 表 16-1 默认值已生效）：会话 12h/2h、端口 8000、后写覆盖、首页按招标年份统计、整页 OCR 不提前。
15. **台账序号**：`bids.ledger_seq` 在导入或新建时一次性分配，列表筛选与排序只影响展示顺序，导出的台账序号保持稳定。
16. **结果枚举**：新增「放弃」`abandon`，旧库启动时自动重建 `bids` 表并搬移数据完成迁移（`app/db.py`）。
17. **评分卡 Excel 导入**：`/scorecards/import` 按列名识别「评分卡」版式工作表，一个工作簿可批量建卡，先预览再确认；确认阶段以流式进度回传（`app/scorecard_importer.py`）。另提供空白模板下载。
18. **文件运维**：文件列表分页；按状态筛选；`已删除但残留分片/向量` 可一键清理（`/files/purge-pending`）；重处理与删除会先清理任务与人员/业绩表的外键引用，业务记录只解除文件指针不删除。
19. **上传上限**：默认单文件 600MB（`settings.max_upload_mb`，页面可改）。

## 6.1 OCR 工具编译

内嵌图片识别依赖本地编译的 `tools/bin/kbocr`（已被 .gitignore 排除），首次使用前执行：

```bash
make ocr
```

需要 macOS 自带的 Xcode 命令行工具（`swiftc`）。未编译时平台其余功能正常，仅图片识别被跳过。

## 7. 测试

```bash
make test
```

覆盖：未登录重定向与 401、CSRF、三角色权限、停用即失效、明文密码不落库、种子导入 12 条/15 条对手/8 条报价/遵义 -19.0%、重复导入不产生重复、导出 44 列格式、切分与分类、精确去重、扫描件 needs_ocr、嵌入不可用置 failed、混合检索与高亮、删除清空片段与向量、备份与恢复、评分卡阈值与建议、台账序号稳定性、库表迁移、文件分页/进度/重处理/残留清理、评分卡 Excel 导入与删除、列表筛选与布局。当前共 82 项全绿。
