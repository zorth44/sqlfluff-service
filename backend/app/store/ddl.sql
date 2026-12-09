PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;

CREATE TABLE schema_meta (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE users (
  id                   INTEGER PRIMARY KEY AUTOINCREMENT,
  username             TEXT NOT NULL UNIQUE,
  display_name         TEXT NOT NULL DEFAULT '',
  password_hash        TEXT,                    -- scrypt$... ; NULL for proxy users
  role                 TEXT NOT NULL CHECK (role IN ('viewer','operator','admin')),
  is_active            INTEGER NOT NULL DEFAULT 1,
  must_change_password INTEGER NOT NULL DEFAULT 0,
  auth_source          TEXT NOT NULL DEFAULT 'local' CHECK (auth_source IN ('local','proxy')),
  created_at           TEXT NOT NULL,
  updated_at           TEXT NOT NULL,
  last_login_at        TEXT
);

CREATE TABLE sessions (
  id           TEXT PRIMARY KEY,               -- sha256(cookie token), hex
  user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  csrf_token   TEXT NOT NULL,
  created_at   TEXT NOT NULL,
  expires_at   TEXT NOT NULL,
  last_seen_at TEXT NOT NULL,
  ip           TEXT,
  user_agent   TEXT
);
CREATE INDEX idx_sessions_user    ON sessions(user_id);
CREATE INDEX idx_sessions_expires ON sessions(expires_at);

CREATE TABLE login_attempts (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  username   TEXT NOT NULL,
  ip         TEXT,
  success    INTEGER NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX idx_login_lookup ON login_attempts(username, ip, created_at);

CREATE TABLE targets (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  name            TEXT NOT NULL UNIQUE,
  base_url        TEXT NOT NULL,
  enabled         INTEGER NOT NULL DEFAULT 1,
  tls_verify      INTEGER NOT NULL DEFAULT 1,
  ca_bundle_path  TEXT,
  resolved_ip     TEXT,
  resolved_at     TEXT,
  service_version TEXT,
  environment     TEXT,
  created_at      TEXT NOT NULL,
  updated_at      TEXT NOT NULL,
  created_by      INTEGER REFERENCES users(id) ON DELETE SET NULL
);

CREATE TABLE datasources (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  name           TEXT NOT NULL UNIQUE,
  db_type        TEXT NOT NULL DEFAULT 'mysql',   -- mysql|sqlite
  host           TEXT,
  port           INTEGER DEFAULT 3306,
  username       TEXT,
  password       TEXT,                            -- never returned by the API
  database_name  TEXT,
  raw_url        TEXT,                            -- alternative to structured fields
  is_active      INTEGER NOT NULL DEFAULT 0,
  last_status    TEXT,                            -- ok|error
  last_error     TEXT,
  last_tested_at TEXT,
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL
);
CREATE INDEX idx_datasources_active ON datasources(is_active);

CREATE TABLE health_snapshots (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  target_id       INTEGER NOT NULL REFERENCES targets(id) ON DELETE CASCADE,
  checked_at      TEXT NOT NULL,
  http_status     INTEGER,
  response_ms     INTEGER,
  overall_status  TEXT NOT NULL,               -- healthy|warning|unhealthy|unreachable
  service_version TEXT,
  checks_json     TEXT NOT NULL,
  error           TEXT
);
CREATE INDEX idx_health_target_time ON health_snapshots(target_id, checked_at DESC);

CREATE TABLE sync_state (
  key        TEXT PRIMARY KEY,
  value_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

-- T1 read model -------------------------------------------------------------

CREATE TABLE read_model_jobs (
  job_id                    TEXT PRIMARY KEY,
  src_row_id                INTEGER NOT NULL UNIQUE,
  status                    TEXT NOT NULL,
  submission_type           TEXT NOT NULL,
  dialect                   TEXT NOT NULL,
  user_id                   TEXT NOT NULL,
  product_name              TEXT NOT NULL,
  boc_batch_number          TEXT,
  boc_task_number           TEXT,
  source_path               TEXT NOT NULL,
  rules_json                TEXT,
  error_message             TEXT,
  cancelled                 INTEGER NOT NULL DEFAULT 0,
  failure_class             TEXT,
  src_created_at            TEXT NOT NULL,
  src_updated_at            TEXT NOT NULL,
  expansion_lease_expires_at TEXT,
  expansion_started_at      TEXT,
  task_total                INTEGER NOT NULL DEFAULT 0,
  task_pending              INTEGER NOT NULL DEFAULT 0,
  task_in_progress          INTEGER NOT NULL DEFAULT 0,
  task_success              INTEGER NOT NULL DEFAULT 0,
  task_failure              INTEGER NOT NULL DEFAULT 0,
  task_skipped_invalid      INTEGER NOT NULL DEFAULT 0,
  task_clean                INTEGER NOT NULL DEFAULT 0,
  files_with_violations     INTEGER NOT NULL DEFAULT 0,
  sql_lines                 INTEGER NOT NULL DEFAULT 0,
  violations_total          INTEGER NOT NULL DEFAULT 0,
  sev_info                  INTEGER NOT NULL DEFAULT 0,
  sev_minor                 INTEGER NOT NULL DEFAULT 0,
  sev_major                 INTEGER NOT NULL DEFAULT 0,
  sev_blocker               INTEGER NOT NULL DEFAULT 0,
  sev_critical              INTEGER NOT NULL DEFAULT 0,
  sev_unknown               INTEGER NOT NULL DEFAULT 0,
  blocking_total            INTEGER NOT NULL DEFAULT 0,
  appealed_total            INTEGER NOT NULL DEFAULT 0,
  appealed_null             INTEGER NOT NULL DEFAULT 0,
  unmapped_total            INTEGER NOT NULL DEFAULT 0,
  last_task_updated_at      TEXT,
  is_terminal               INTEGER NOT NULL DEFAULT 0,
  finalizing                INTEGER NOT NULL DEFAULT 0,
  terminal_seen_at          TEXT,
  tasks_synced              INTEGER NOT NULL DEFAULT 0,
  rules_synced              INTEGER NOT NULL DEFAULT 0,
  first_seen_at             TEXT NOT NULL,
  last_synced_at            TEXT NOT NULL
);
CREATE INDEX idx_rm_jobs_created        ON read_model_jobs(src_created_at DESC);
CREATE INDEX idx_rm_jobs_status_created ON read_model_jobs(status, src_created_at DESC);
CREATE INDEX idx_rm_jobs_dialect        ON read_model_jobs(dialect, src_created_at DESC);
CREATE INDEX idx_rm_jobs_product        ON read_model_jobs(product_name, src_created_at DESC);
CREATE INDEX idx_rm_jobs_user           ON read_model_jobs(user_id, src_created_at DESC);
CREATE INDEX idx_rm_jobs_boc_batch      ON read_model_jobs(boc_batch_number, src_created_at DESC);
CREATE INDEX idx_rm_jobs_terminal       ON read_model_jobs(is_terminal, src_created_at DESC);
CREATE INDEX idx_rm_jobs_failure        ON read_model_jobs(failure_class, src_created_at DESC);

CREATE TABLE read_model_tasks (
  task_id                   TEXT PRIMARY KEY,
  job_id                    TEXT NOT NULL REFERENCES read_model_jobs(job_id) ON DELETE CASCADE,
  status                    TEXT NOT NULL,
  source_file_path          TEXT,
  file_name                 TEXT,
  sql_lines                 INTEGER,
  total_violations          INTEGER,
  critical_violations_legacy INTEGER,
  sev_info                  INTEGER,
  sev_minor                 INTEGER,
  sev_major                 INTEGER,
  sev_blocker               INTEGER,
  sev_critical              INTEGER,
  sev_unknown               INTEGER,
  priority                  INTEGER,
  attempt_count             INTEGER,
  retry_count               INTEGER,
  error_message             TEXT,
  last_error                TEXT,
  failure_class             TEXT,
  is_skipped_invalid        INTEGER NOT NULL DEFAULT 0,
  result_file_path          TEXT,
  claim_id                  TEXT,
  worker_id                 TEXT,
  claimed_at                TEXT,
  started_at                TEXT,
  finished_at               TEXT,
  next_attempt_at           TEXT,
  lease_expires_at          TEXT,
  src_created_at            TEXT,
  src_updated_at            TEXT,
  first_seen_at             TEXT NOT NULL,
  last_synced_at            TEXT NOT NULL
);
CREATE INDEX idx_rm_tasks_job        ON read_model_tasks(job_id);
CREATE INDEX idx_rm_tasks_status_upd ON read_model_tasks(status, src_updated_at);
CREATE INDEX idx_rm_tasks_failure    ON read_model_tasks(failure_class, src_created_at DESC);
CREATE INDEX idx_rm_tasks_worker     ON read_model_tasks(worker_id, finished_at DESC);
CREATE INDEX idx_rm_tasks_lease      ON read_model_tasks(lease_expires_at);

CREATE TABLE read_model_job_rules (
  job_id            TEXT NOT NULL REFERENCES read_model_jobs(job_id) ON DELETE CASCADE,
  rule_code         TEXT NOT NULL,
  rule_name         TEXT,
  severity_level    TEXT,
  hits              INTEGER NOT NULL,
  files             INTEGER NOT NULL,
  appealed_hits     INTEGER NOT NULL,
  null_appealed_hits INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (job_id, rule_code)
);
CREATE INDEX idx_rm_rules_rule ON read_model_job_rules(rule_code, job_id);

CREATE TABLE worker_attribution (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id       TEXT NOT NULL,
  job_id        TEXT NOT NULL,
  worker_id     TEXT NOT NULL,
  claim_id      TEXT NOT NULL,
  first_seen_at TEXT NOT NULL,                 -- console UTC
  last_seen_at  TEXT NOT NULL,                 -- console UTC
  outcome       TEXT,                          -- SUCCESS|FAILURE|UNKNOWN at close
  outcome_at    TEXT,
  UNIQUE (task_id, claim_id)
);
CREATE INDEX idx_attr_worker ON worker_attribution(worker_id, last_seen_at DESC);
CREATE INDEX idx_attr_task   ON worker_attribution(task_id);

CREATE TABLE worker_snapshots (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  worker_id          TEXT NOT NULL,
  hostname           TEXT,
  pid                INTEGER,
  status             TEXT,
  heartbeat_at       TEXT,                     -- service Python-UTC clock
  current_task_count INTEGER,
  state              TEXT NOT NULL,            -- active|silent|dead|stopped
  observed_at        TEXT NOT NULL
);
CREATE INDEX idx_worker_snap ON worker_snapshots(worker_id, observed_at DESC);

-- T2 rollups ----------------------------------------------------------------

CREATE TABLE agg_daily_totals (
  day                   TEXT PRIMARY KEY,      -- YYYY-MM-DD, server-clock day
  jobs_created          INTEGER NOT NULL DEFAULT 0,
  jobs_completed        INTEGER NOT NULL DEFAULT 0,
  jobs_partial          INTEGER NOT NULL DEFAULT 0,
  jobs_failed           INTEGER NOT NULL DEFAULT 0,
  tasks_total           INTEGER NOT NULL DEFAULT 0,
  tasks_success         INTEGER NOT NULL DEFAULT 0,
  tasks_failure         INTEGER NOT NULL DEFAULT 0,
  tasks_skipped_invalid INTEGER NOT NULL DEFAULT 0,
  sql_lines             INTEGER NOT NULL DEFAULT 0,
  violations_total      INTEGER NOT NULL DEFAULT 0,
  sev_info              INTEGER NOT NULL DEFAULT 0,
  sev_minor             INTEGER NOT NULL DEFAULT 0,
  sev_major             INTEGER NOT NULL DEFAULT 0,
  sev_blocker           INTEGER NOT NULL DEFAULT 0,
  sev_critical          INTEGER NOT NULL DEFAULT 0,
  sev_unknown           INTEGER NOT NULL DEFAULT 0,
  blocking_total        INTEGER NOT NULL DEFAULT 0,
  appealed_total        INTEGER NOT NULL DEFAULT 0,
  unmapped_total        INTEGER NOT NULL DEFAULT 0,
  clean_files           INTEGER NOT NULL DEFAULT 0,
  computed_at           TEXT NOT NULL
);

CREATE TABLE agg_daily_dim (
  day                   TEXT NOT NULL,
  dim_type              TEXT NOT NULL CHECK (dim_type IN ('product','user','dialect','submission_type')),
  dim_value             TEXT NOT NULL,
  jobs_created          INTEGER NOT NULL DEFAULT 0,
  jobs_completed        INTEGER NOT NULL DEFAULT 0,
  jobs_partial          INTEGER NOT NULL DEFAULT 0,
  jobs_failed           INTEGER NOT NULL DEFAULT 0,
  tasks_total           INTEGER NOT NULL DEFAULT 0,
  tasks_success         INTEGER NOT NULL DEFAULT 0,
  tasks_failure         INTEGER NOT NULL DEFAULT 0,
  tasks_skipped_invalid INTEGER NOT NULL DEFAULT 0,
  violations_total      INTEGER NOT NULL DEFAULT 0,
  blocking_total        INTEGER NOT NULL DEFAULT 0,
  appealed_total        INTEGER NOT NULL DEFAULT 0,
  unmapped_total        INTEGER NOT NULL DEFAULT 0,
  clean_files           INTEGER NOT NULL DEFAULT 0,
  computed_at           TEXT NOT NULL,
  PRIMARY KEY (day, dim_type, dim_value)
);
CREATE INDEX idx_agg_dim_lookup ON agg_daily_dim(dim_type, day, dim_value);

CREATE TABLE agg_daily_rules (
  day            TEXT NOT NULL,
  rule_code      TEXT NOT NULL,
  severity_level TEXT,
  hits           INTEGER NOT NULL DEFAULT 0,
  files          INTEGER NOT NULL DEFAULT 0,
  appealed_hits  INTEGER NOT NULL DEFAULT 0,
  unmapped_hits  INTEGER NOT NULL DEFAULT 0,
  computed_at    TEXT NOT NULL,
  PRIMARY KEY (day, rule_code, severity_level)
);
CREATE INDEX idx_agg_rules_rule ON agg_daily_rules(rule_code, day);

CREATE TABLE agg_sla_daily (
  day               TEXT NOT NULL,
  group_type        TEXT NOT NULL CHECK (group_type IN ('overall','dialect','product')),
  group_value       TEXT NOT NULL,
  n_tasks           INTEGER NOT NULL,
  queue_p50_ms      INTEGER,
  queue_p95_ms      INTEGER,
  proc_p50_ms       INTEGER,
  proc_p95_ms       INTEGER,
  over_30m          INTEGER NOT NULL DEFAULT 0,
  computed_at       TEXT NOT NULL,
  PRIMARY KEY (day, group_type, group_value)
);

-- Ops state -----------------------------------------------------------------

CREATE TABLE saved_views (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  owner_id   INTEGER REFERENCES users(id) ON DELETE CASCADE,
  module     TEXT NOT NULL,
  name       TEXT NOT NULL,
  query_json TEXT NOT NULL,
  is_shared  INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (owner_id, module, name)
);
CREATE INDEX idx_views_module ON saved_views(module, is_shared);

CREATE TABLE alert_thresholds (
  key        TEXT PRIMARY KEY,
  value_json TEXT NOT NULL,
  updated_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE mutation_operations (
  operation_id  TEXT PRIMARY KEY,
  user_id       INTEGER REFERENCES users(id) ON DELETE SET NULL,
  action        TEXT NOT NULL,
  request_json  TEXT NOT NULL,
  response_json TEXT,
  status        TEXT NOT NULL CHECK (status IN ('in_flight','done','failed')),
  created_at    TEXT NOT NULL,
  completed_at  TEXT
);
CREATE INDEX idx_mutations_created ON mutation_operations(created_at DESC);

CREATE TABLE audit_log (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at         TEXT NOT NULL,
  actor_id           INTEGER REFERENCES users(id) ON DELETE SET NULL,
  actor_name         TEXT NOT NULL,
  actor_role         TEXT NOT NULL,
  auth_mode          TEXT NOT NULL,
  action             TEXT NOT NULL,
  target_type        TEXT NOT NULL,
  target_ids_json    TEXT NOT NULL,
  params_json        TEXT NOT NULL,
  before_state_json  TEXT,
  result             TEXT NOT NULL CHECK (result IN ('success','partial','failure','blocked','error')),
  result_detail_json TEXT,
  service_request_id TEXT,
  duration_ms        INTEGER,
  request_id         TEXT NOT NULL,
  ip                 TEXT,
  prev_hash          TEXT NOT NULL,
  entry_hash         TEXT NOT NULL
);
CREATE INDEX idx_audit_time   ON audit_log(created_at DESC);
CREATE INDEX idx_audit_actor  ON audit_log(actor_id, created_at DESC);
CREATE INDEX idx_audit_action ON audit_log(action, created_at DESC);
CREATE INDEX idx_audit_target ON audit_log(target_type, created_at DESC);

CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;

CREATE TABLE slow_query_log (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at     TEXT NOT NULL,
  tier           TEXT NOT NULL,
  statement_name TEXT NOT NULL,
  duration_ms    INTEGER NOT NULL,
  row_count      INTEGER,
  endpoint       TEXT,
  request_id     TEXT
);
CREATE INDEX idx_slow_time ON slow_query_log(created_at DESC);

CREATE TABLE upstream_call_log (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at         TEXT NOT NULL,
  target_id          INTEGER,
  method             TEXT NOT NULL,
  path               TEXT NOT NULL,
  http_status        INTEGER,
  duration_ms        INTEGER,
  service_request_id TEXT,
  request_id         TEXT,
  error              TEXT
);
CREATE INDEX idx_upstream_time ON upstream_call_log(created_at DESC);

CREATE TABLE integrity_runs (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at    TEXT NOT NULL,
  finished_at   TEXT,
  status        TEXT NOT NULL CHECK (status IN ('running','done','failed')),
  results_json  TEXT,
  triggered_by  INTEGER REFERENCES users(id) ON DELETE SET NULL
);

-- Explorer / read-only SQL console -----------------------------------------

CREATE TABLE saved_queries (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  name        TEXT NOT NULL UNIQUE,
  description TEXT NOT NULL DEFAULT '',
  sql_text    TEXT NOT NULL,
  category    TEXT NOT NULL DEFAULT '自定义',
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL
);

CREATE TABLE query_history (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  sql_text    TEXT NOT NULL,
  dialect     TEXT,
  row_count   INTEGER NOT NULL DEFAULT 0,
  duration_ms INTEGER NOT NULL DEFAULT 0,
  status      TEXT NOT NULL CHECK (status IN ('success','error','blocked')),
  error       TEXT,
  created_at  TEXT NOT NULL
);
CREATE INDEX idx_query_history_created ON query_history(created_at DESC);
CREATE INDEX idx_query_history_status  ON query_history(status, created_at DESC);

-- Multi-service monitoring hub ---------------------------------------------

CREATE TABLE monitored_services (
  id                INTEGER PRIMARY KEY AUTOINCREMENT,
  name              TEXT NOT NULL UNIQUE,
  plugin_type       TEXT NOT NULL,
  description       TEXT NOT NULL DEFAULT '',
  group_name        TEXT NOT NULL DEFAULT '默认分组',
  config_json       TEXT NOT NULL,
  enabled           INTEGER NOT NULL DEFAULT 1,
  poll_interval_s   INTEGER NOT NULL DEFAULT 60,
  last_status       TEXT,
  last_latency_ms   INTEGER,
  last_summary      TEXT,
  last_metrics_json TEXT,
  last_error        TEXT,
  last_probed_at    TEXT,
  created_at        TEXT NOT NULL,
  updated_at        TEXT NOT NULL
);
CREATE INDEX idx_monitored_services_enabled ON monitored_services(enabled);

CREATE TABLE service_probe_snapshots (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  service_id   INTEGER NOT NULL REFERENCES monitored_services(id) ON DELETE CASCADE,
  probed_at    TEXT NOT NULL,
  status       TEXT NOT NULL,
  latency_ms   INTEGER,
  summary      TEXT,
  metrics_json TEXT,
  error        TEXT
);
CREATE INDEX idx_service_probes_service_time
  ON service_probe_snapshots(service_id, probed_at DESC);
CREATE INDEX idx_service_probes_time ON service_probe_snapshots(probed_at DESC);
