"""
SQLite 数据库模块 — 晨报 MVP
五张表: competitors, scrapes, changes, pipeline_steps, pipeline_runs
"""

import sqlite3
import os
from datetime import datetime, timezone

from .config import get_app_data_dir

DB_PATH = os.environ.get(
    "WUKONG_DB_PATH",
    os.path.join(get_app_data_dir(), "wukong.db"),
)

SCHEMA = """
-- 竞品配置
CREATE TABLE IF NOT EXISTS competitors (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    url         TEXT NOT NULL,
    blog_url    TEXT,          -- 博客/更新日志 URL
    pricing_url TEXT,          -- 定价页 URL (如果不同于主 URL)
    is_active   INTEGER DEFAULT 1,  -- 0=暂停抓取
    created_at  TEXT NOT NULL
);

-- 抓取记录
CREATE TABLE IF NOT EXISTS scrapes (
    id              INTEGER PRIMARY KEY,
    competitor_id   INTEGER NOT NULL,
    scraped_at      TEXT NOT NULL,
    page_url        TEXT NOT NULL,
    page_type       TEXT,           -- 'static' | 'dynamic'
    raw_html        TEXT,
    raw_text        TEXT,
    text_hash       TEXT,           -- SHA-256 of raw_text
    http_status     INTEGER,
    response_time_ms INTEGER,
    structured_json TEXT,           -- Claude API 返回的 JSON
    status          TEXT DEFAULT 'pending',  -- pending|success|failed|blocked
    error_message   TEXT,
    FOREIGN KEY (competitor_id) REFERENCES competitors(id)
);

-- 检测到的变更
CREATE TABLE IF NOT EXISTS changes (
    id              INTEGER PRIMARY KEY,
    scrape_id       INTEGER NOT NULL,
    change_type     TEXT NOT NULL,  -- 产品变更|市场信号|常规更新
    title           TEXT NOT NULL,
    location        TEXT,
    description     TEXT,
    impact_level    TEXT,           -- high|medium|low
    impact_summary  TEXT,
    FOREIGN KEY (scrape_id) REFERENCES scrapes(id)
);

-- Pipeline 检查点（断点续传核心）
CREATE TABLE IF NOT EXISTS pipeline_steps (
    id              INTEGER PRIMARY KEY,
    step_id         TEXT UNIQUE,       -- {date}_{competitor_id}_{stage}
    pipeline_run_id TEXT NOT NULL,     -- 同一次运行的关联 ID
    competitor_id   INTEGER NOT NULL,
    stage           TEXT NOT NULL,     -- scrape|clean|summarize|assemble|send
    status          TEXT DEFAULT 'pending',  -- pending|running|success|failed
    retry_count     INTEGER DEFAULT 0,
    input_hash      TEXT,              -- 输入数据的 SHA-256
    output_ref      TEXT,              -- JSON: 输出在对应表中的引用
    error_log       TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    FOREIGN KEY (competitor_id) REFERENCES competitors(id)
);

-- Pipeline 运行记录
CREATE TABLE IF NOT EXISTS pipeline_runs (
    id              INTEGER PRIMARY KEY,
    run_id          TEXT UNIQUE,       -- {date}_{competitor_id}
    competitor_id   INTEGER NOT NULL,
    run_date        TEXT NOT NULL,     -- 目标日期 (YYYY-MM-DD)
    overall_status  TEXT DEFAULT 'running',  -- running|success|partial_failure|failed
    started_at      TEXT NOT NULL,
    finished_at     TEXT,
    FOREIGN KEY (competitor_id) REFERENCES competitors(id)
);

-- 索引
CREATE INDEX IF NOT EXISTS idx_scrapes_competitor ON scrapes(competitor_id, scraped_at);
CREATE INDEX IF NOT EXISTS idx_changes_scrape ON changes(scrape_id);
CREATE INDEX IF NOT EXISTS idx_pipeline_steps_run ON pipeline_steps(pipeline_run_id);
CREATE INDEX IF NOT EXISTS idx_pipeline_runs_date ON pipeline_runs(run_date);
"""


def get_db(path: str = None) -> sqlite3.Connection:
    """获取数据库连接。自动创建表和索引。"""
    db_path = path or DB_PATH
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    return conn


def now_iso() -> str:
    """返回 ISO 8601 格式的当前 UTC 时间。"""
    return datetime.now(timezone.utc).isoformat()
