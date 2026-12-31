-- 投标知识库平台 第一版建表语句（第五章权威定义 + 附录 B 预留表）
-- 所有表统一含 created_at / updated_at（文本，ISO 8601，本地时间）
-- {{EMBED_DIM}} 在 db.init_db 中按 EMBED_DIM 替换，首次建库后不得更改

CREATE TABLE IF NOT EXISTS users (
  id            INTEGER PRIMARY KEY,
  username      TEXT NOT NULL UNIQUE,          -- 登录名，小写字母与数字
  display_name  TEXT NOT NULL,
  password_hash BLOB NOT NULL,                 -- pbkdf2_hmac 输出 32 字节
  salt          BLOB NOT NULL,                 -- 16 字节随机盐
  role          TEXT NOT NULL CHECK (role IN ('admin','bidder','viewer')),
  is_active     INTEGER NOT NULL DEFAULT 1,    -- 0 为停用，停用后会话立即失效
  last_login_at TEXT,
  created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at    TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS sessions (
  token        TEXT PRIMARY KEY,               -- 32 字节随机数的十六进制
  user_id      INTEGER NOT NULL REFERENCES users(id),
  csrf_token   TEXT NOT NULL,
  created_at   TEXT NOT NULL,
  expires_at   TEXT NOT NULL,                  -- 绝对时长 12 小时
  last_seen_at TEXT NOT NULL,                  -- 空闲超过 2 小时失效
  updated_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);

CREATE TABLE IF NOT EXISTS audit_log (
  id          INTEGER PRIMARY KEY,
  user_id     INTEGER,
  action      TEXT NOT NULL,
  object_type TEXT,
  object_id   INTEGER,
  detail      TEXT,
  created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_audit_user_action ON audit_log(user_id, action);

CREATE TABLE IF NOT EXISTS bids (
  id INTEGER PRIMARY KEY,
  ledger_seq INTEGER,                         -- 稳定台账序号：导入/新建时分配，不随筛选排序变化
  planned_end_date TEXT,                      -- 预计项目结束日期（V2）
  actual_months REAL,                         -- 实际投入人月数（V2，人工补录）
  actual_labor_cost REAL,                     -- 实际人工成本，不含差旅复核（V2）
  project_name TEXT NOT NULL,                  -- 项目名称*
  year INTEGER NOT NULL,                       -- 招标年份*
  industry TEXT, region TEXT, purchaser TEXT,
  procurement_method TEXT,
  notice_date TEXT, deadline_date TEXT,        -- ISO 日期 YYYY-MM-DD；仅有年月时写 YYYY-MM
  budget_amount REAL, control_price REAL,
  service_summary TEXT, service_period TEXT,
  price_formula TEXT, scoring_summary TEXT, qualification_summary TEXT,
  our_price REAL,
  win_price REAL,
  price_note TEXT,
  tech_score REAL, business_score REAL, price_score REAL, total_score REAL,
  rank INTEGER,
  result TEXT NOT NULL CHECK (result IN ('win','lose','void','pending','abandon')),
  lose_reason TEXT, disqualify_reason TEXT,
  actual_cost REAL, gross_profit REAL,
  customer_feedback TEXT, review_note TEXT,
  tender_file_path TEXT, bid_file_path TEXT, clarification_file_path TEXT, contract_file_path TEXT,
  notice_url TEXT,
  data_source TEXT CHECK (data_source IN ('public','internal')),
  created_by INTEGER REFERENCES users(id), updated_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_bids_year_result ON bids(year, result);
CREATE INDEX IF NOT EXISTS idx_bids_name_year ON bids(project_name, year);
CREATE UNIQUE INDEX IF NOT EXISTS idx_bids_ledger_seq ON bids(ledger_seq);
CREATE UNIQUE INDEX IF NOT EXISTS idx_bids_notice_url ON bids(notice_url) WHERE notice_url <> '';

CREATE TABLE IF NOT EXISTS bid_competitors (
  id INTEGER PRIMARY KEY,
  bid_id INTEGER NOT NULL REFERENCES bids(id) ON DELETE CASCADE,
  sort_order INTEGER NOT NULL,
  name TEXT NOT NULL, price REAL, score REAL,
  source TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual','backfill')),
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  UNIQUE (bid_id, sort_order)
);
CREATE INDEX IF NOT EXISTS idx_competitors_bid ON bid_competitors(bid_id);

CREATE TABLE IF NOT EXISTS scorecards (
  id INTEGER PRIMARY KEY,
  project_name TEXT NOT NULL,
  bid_id INTEGER REFERENCES bids(id),
  eligibility_status TEXT CHECK (eligibility_status IN ('pass','fail','clarify','alternative','consortium','')),
  note TEXT,
  threshold_go REAL NOT NULL DEFAULT 7,
  threshold_caution REAL NOT NULL DEFAULT 5,
  created_by INTEGER REFERENCES users(id),
  source TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual','matrix')),
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS scorecard_items (
  id INTEGER PRIMARY KEY,
  scorecard_id INTEGER NOT NULL REFERENCES scorecards(id) ON DELETE CASCADE,
  sort_order INTEGER NOT NULL,
  dimension TEXT NOT NULL,
  weight REAL NOT NULL,
  score REAL,
  evidence_ref TEXT,
  tip TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  UNIQUE (scorecard_id, sort_order)
);

CREATE TABLE IF NOT EXISTS files (
  id INTEGER PRIMARY KEY,
  original_name TEXT NOT NULL,
  stored_name TEXT NOT NULL,
  ext TEXT NOT NULL,
  doc_type TEXT NOT NULL CHECK (doc_type IN ('tender','bid','contract','certificate','other')),
  size_bytes INTEGER NOT NULL,
  sha256 TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('uploaded','queued','parsing','chunking','embedding','indexed','needs_ocr','failed')),
  error_msg TEXT,
  pages_total INTEGER, pages_done INTEGER,
  chunks_total INTEGER, chunks_indexed INTEGER, chunks_evidence INTEGER, chunks_duplicate INTEGER,
  uploaded_by INTEGER REFERENCES users(id),
  processed_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_files_status ON files(status);

-- 内嵌图片：抽取留档 + 本地 OCR 结果，文字以证据类片段参与检索
CREATE TABLE IF NOT EXISTS file_images (
  id           INTEGER PRIMARY KEY,
  file_id      INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
  seq          INTEGER NOT NULL,               -- 文件内图片序号，从 1 起
  page_no      INTEGER,                        -- PDF 才有页码；DOCX 为空
  stored_name  TEXT NOT NULL,                  -- 相对 data/images/{file_id}/ 的文件名
  ext          TEXT NOT NULL,
  size_bytes   INTEGER NOT NULL,
  width        INTEGER, height INTEGER,
  ocr_status   TEXT NOT NULL DEFAULT 'pending'
               CHECK (ocr_status IN ('pending','done','skipped','failed')),
  ocr_text     TEXT,
  char_count   INTEGER NOT NULL DEFAULT 0,
  chunk_id     INTEGER,                        -- 识别文本对应的片段
  created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at   TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  UNIQUE (file_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_images_file ON file_images(file_id);

CREATE TABLE IF NOT EXISTS file_chunks (
  id INTEGER PRIMARY KEY,
  file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
  seq INTEGER NOT NULL,
  category TEXT NOT NULL CHECK (category IN ('content','evidence')),
  heading_path TEXT,
  page_no INTEGER,
  para_start INTEGER, para_end INTEGER,
  text TEXT NOT NULL,
  text_seg TEXT NOT NULL,
  char_count INTEGER NOT NULL,
  content_hash TEXT NOT NULL,
  dup_of INTEGER REFERENCES file_chunks(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  UNIQUE (file_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_chunks_hash ON file_chunks(content_hash);
CREATE INDEX IF NOT EXISTS idx_chunks_file ON file_chunks(file_id);

CREATE VIRTUAL TABLE IF NOT EXISTS file_chunks_fts USING fts5(
  text_seg,
  content='file_chunks',
  content_rowid='id',
  tokenize='unicode61'
);

CREATE TRIGGER IF NOT EXISTS file_chunks_ai AFTER INSERT ON file_chunks BEGIN
  INSERT INTO file_chunks_fts(rowid, text_seg) VALUES (new.id, new.text_seg);
END;
CREATE TRIGGER IF NOT EXISTS file_chunks_ad AFTER DELETE ON file_chunks BEGIN
  INSERT INTO file_chunks_fts(file_chunks_fts, rowid, text_seg) VALUES ('delete', old.id, old.text_seg);
END;
CREATE TRIGGER IF NOT EXISTS file_chunks_au AFTER UPDATE ON file_chunks BEGIN
  INSERT INTO file_chunks_fts(file_chunks_fts, rowid, text_seg) VALUES ('delete', old.id, old.text_seg);
  INSERT INTO file_chunks_fts(rowid, text_seg) VALUES (new.id, new.text_seg);
END;

CREATE VIRTUAL TABLE IF NOT EXISTS vec_chunks USING vec0(
  chunk_id INTEGER PRIMARY KEY,
  embedding FLOAT[{{EMBED_DIM}}]
);

CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY,
  file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
  status TEXT NOT NULL CHECK (status IN ('queued','running','done','failed')),
  attempts INTEGER NOT NULL DEFAULT 0,
  error TEXT,
  started_at TEXT,
  finished_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status, id);

CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- ===== 附录 B 第二版预留表（第一版建表但暂不使用） =====
CREATE TABLE IF NOT EXISTS persons (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL, title TEXT, grade TEXT,
  employment TEXT CHECK (employment IN ('active','left','leave')), availability TEXT,
  education TEXT, professional_title TEXT, certificate_name TEXT, certificate_no TEXT,
  certificate_valid_until TEXT, expertise TEXT, projects_roles TEXT,
  labor_relation TEXT, occupancy TEXT, secrecy TEXT,
  scan_file_id INTEGER REFERENCES files(id), scan_page_no INTEGER,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS performances (
  id INTEGER PRIMARY KEY,
  bid_id INTEGER REFERENCES bids(id), project_name TEXT NOT NULL,
  customer TEXT, amount REAL, service_summary TEXT, start_date TEXT, end_date TEXT,
  acceptance TEXT CHECK (acceptance IN ('accepted','ongoing','pending')), showable INTEGER,
  contract_file_id INTEGER REFERENCES files(id), contract_pages TEXT,
  acceptance_file_id INTEGER REFERENCES files(id), acceptance_pages TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS components (
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE, comp_type TEXT, name TEXT,
  industry TEXT, customer_type TEXT, version TEXT, owner TEXT,
  audit_status TEXT CHECK (audit_status IN ('pending','approved','rejected','retired')), secrecy TEXT, summary TEXT,
  source_chunk_id INTEGER REFERENCES file_chunks(id),
  source_project TEXT, historical_score REAL,
  source_deleted_at TEXT,
  source_snapshot TEXT,
  source_file_id INTEGER REFERENCES files(id),
  source_content_hash TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS cost_items (
  id INTEGER PRIMARY KEY,
  category TEXT, item TEXT, value REAL, unit TEXT,
  note TEXT, data_source TEXT, updated_on TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- ===== 第二版业务表 =====
CREATE TABLE IF NOT EXISTS bid_file_links (
  id INTEGER PRIMARY KEY,
  bid_id INTEGER NOT NULL REFERENCES bids(id) ON DELETE CASCADE,
  file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
  link_type TEXT NOT NULL CHECK (link_type IN ('tender','bid','clarification','contract','other')),
  is_primary INTEGER NOT NULL DEFAULT 0,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  UNIQUE (bid_id, file_id, link_type)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_links_primary
  ON bid_file_links(bid_id) WHERE link_type='tender' AND is_primary=1;
CREATE INDEX IF NOT EXISTS idx_links_file ON bid_file_links(file_id);

CREATE TABLE IF NOT EXISTS tender_requirements (
  id INTEGER PRIMARY KEY,
  file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
  seq INTEGER NOT NULL,
  req_type TEXT NOT NULL CHECK (req_type IN ('qualification','scoring','deliverable','other')),
  requirement TEXT NOT NULL,
  clause_ref TEXT,
  dimension TEXT,
  response_status TEXT NOT NULL DEFAULT 'pending'
    CHECK (response_status IN ('satisfied','clarify','alternative','consortium','unmet','pending')),
  evidence_ref TEXT,
  match_refs TEXT,
  source TEXT NOT NULL DEFAULT 'extract' CHECK (source IN ('extract','manual','model')),
  extract_confidence REAL,
  needs_review INTEGER NOT NULL DEFAULT 0,
  confirmed_by INTEGER REFERENCES users(id),
  confirmed_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  UNIQUE (file_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_requirements_file ON tender_requirements(file_id, req_type);
CREATE INDEX IF NOT EXISTS idx_requirements_dimension ON tender_requirements(file_id, dimension);

CREATE TABLE IF NOT EXISTS bid_drafts (
  id INTEGER PRIMARY KEY,
  bid_id INTEGER NOT NULL REFERENCES bids(id),
  draft_type TEXT NOT NULL CHECK (draft_type IN ('tech','business')),
  status TEXT NOT NULL DEFAULT 'drafting'
    CHECK (status IN ('drafting','awaiting_review','approved','rejected','obsolete')),
  title TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  parent_draft_id INTEGER REFERENCES bid_drafts(id),
  model TEXT,
  output_file TEXT,
  review_note TEXT,
  created_by INTEGER REFERENCES users(id),
  reviewed_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_drafts_version ON bid_drafts(bid_id, draft_type, version);

CREATE TABLE IF NOT EXISTS draft_sections (
  id INTEGER PRIMARY KEY,
  draft_id INTEGER NOT NULL REFERENCES bid_drafts(id) ON DELETE CASCADE,
  seq INTEGER NOT NULL,
  sort_order INTEGER NOT NULL,
  title TEXT NOT NULL,
  content TEXT NOT NULL DEFAULT '',
  source_type TEXT NOT NULL DEFAULT 'manual' CHECK (source_type IN ('component','generated','manual')),
  source_refs TEXT,
  edited INTEGER NOT NULL DEFAULT 0,
  source_required INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','pending_question','final')),
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  UNIQUE (draft_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_sections_order ON draft_sections(draft_id, sort_order);

CREATE TABLE IF NOT EXISTS agent_messages (
  id INTEGER PRIMARY KEY,
  draft_id INTEGER NOT NULL REFERENCES bid_drafts(id) ON DELETE CASCADE,
  role TEXT NOT NULL CHECK (role IN ('agent','user')),
  conflict_type TEXT CHECK (conflict_type IN (
    'person_occupied','cert_expiring','performance_hidden','no_component','qualification_unmet'
  )),
  section_id INTEGER REFERENCES draft_sections(id),
  message TEXT NOT NULL,
  options_json TEXT,
  chosen TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_agent_messages_draft ON agent_messages(draft_id, id);

CREATE TABLE IF NOT EXISTS price_calcs (
  id INTEGER PRIMARY KEY,
  bid_id INTEGER NOT NULL REFERENCES bids(id),
  staffing_json TEXT NOT NULL,
  region_factor REAL NOT NULL DEFAULT 1,
  other_costs REAL NOT NULL DEFAULT 0,
  cost_floor REAL NOT NULL,
  target_margin REAL NOT NULL,
  suggested_price REAL NOT NULL,
  note TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_price_calcs_bid ON price_calcs(bid_id, id DESC);

CREATE TABLE IF NOT EXISTS component_scores (
  id INTEGER PRIMARY KEY,
  component_id INTEGER NOT NULL REFERENCES components(id),
  bid_id INTEGER NOT NULL REFERENCES bids(id),
  dimension TEXT NOT NULL,
  score REAL NOT NULL,
  max_score REAL NOT NULL DEFAULT 10,
  scorecard_item_id INTEGER REFERENCES scorecard_items(id),
  source_draft_id INTEGER REFERENCES bid_drafts(id),
  registration_key TEXT NOT NULL,
  revision INTEGER NOT NULL DEFAULT 1,
  scored_at TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  UNIQUE (component_id, bid_id, dimension, registration_key),
  UNIQUE (component_id, bid_id, dimension, revision)
);
CREATE INDEX IF NOT EXISTS idx_component_scores_component ON component_scores(component_id, id DESC);

CREATE TABLE IF NOT EXISTS generation_tasks (
  id INTEGER PRIMARY KEY,
  task_type TEXT NOT NULL CHECK (task_type IN ('req_extract','draft_section')),
  ref_id INTEGER NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('queued','running','done','failed','cancelled')),
  progress INTEGER NOT NULL DEFAULT 0,
  result_json TEXT,
  error TEXT,
  started_at TEXT,
  finished_at TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_gentasks_active
  ON generation_tasks(task_type, ref_id) WHERE status IN ('queued','running');

CREATE VIRTUAL TABLE IF NOT EXISTS components_fts USING fts5(
  text_seg, tokenize='unicode61'
);
CREATE VIRTUAL TABLE IF NOT EXISTS vec_components USING vec0(
  component_id INTEGER PRIMARY KEY,
  embedding FLOAT[{{EMBED_DIM}}]
);
