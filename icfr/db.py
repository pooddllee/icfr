"""SQLite 스키마와 연결."""
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS corps (
    corp_code   TEXT PRIMARY KEY,
    corp_name   TEXT,
    stock_code  TEXT,
    modify_date TEXT
);

-- list.json 결과. 원공시와 정정공시 모두 저장.
CREATE TABLE IF NOT EXISTS filings (
    rcept_no        TEXT PRIMARY KEY,
    corp_code       TEXT,
    corp_name       TEXT,
    stock_code      TEXT,
    corp_cls        TEXT,
    report_type     TEXT,   -- A001/F001/F002
    report_nm       TEXT,   -- 원래 보고서명
    base_report_nm  TEXT,   -- [기재정정] 등 접두어를 뗀 이름
    amend_tag       TEXT,   -- 기재정정, 첨부정정, 첨부추가 등 (원공시는 NULL)
    fiscal_period   TEXT,   -- 보고서명 괄호 안 결산기 YYYY.MM
    fiscal_year     INTEGER,
    settle_month    INTEGER,
    rcept_dt        TEXT,
    flr_nm          TEXT,
    rm              TEXT,
    group_key       TEXT,   -- 원공시와 정정공시를 묶는 키
    is_final        INTEGER DEFAULT 0,  -- 묶음 안 최종본
    withdrawn       INTEGER DEFAULT 0   -- rm에 '철'
);
CREATE INDEX IF NOT EXISTS ix_filings_group ON filings(group_key);
CREATE INDEX IF NOT EXISTS ix_filings_corp ON filings(corp_code, fiscal_year);

-- 원문 캐시 상태
CREATE TABLE IF NOT EXISTS documents (
    rcept_no    TEXT PRIMARY KEY,
    status      TEXT,   -- ok / 013 / 014 / error
    message     TEXT,
    path        TEXT,
    size        INTEGER,
    fetched_at  TEXT
);

-- 원문 zip 안의 파일 구성
CREATE TABLE IF NOT EXISTS document_files (
    rcept_no    TEXT,
    file_name   TEXT,
    doc_name    TEXT,   -- 파일 안 DOCUMENT-NAME
    size        INTEGER,
    PRIMARY KEY (rcept_no, file_name)
);

-- API 호출 기록 (일일 한도 관리). 키는 저장하지 않는다.
CREATE TABLE IF NOT EXISTS api_calls (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    kst_date  TEXT,
    ts        TEXT,
    endpoint  TEXT,
    params    TEXT,
    status    TEXT
);
CREATE INDEX IF NOT EXISTS ix_calls_date ON api_calls(kst_date);
"""


def connect(path: str) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con
