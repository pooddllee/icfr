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

-- 2단계 추출 결과. extract 실행 때마다 다시 만든다 (수작업 수정은 별도 테이블에 둔다).
CREATE TABLE IF NOT EXISTS icfr_opinions (
    corp_code TEXT, corp_name TEXT, stock_code TEXT, corp_cls TEXT,
    fiscal_year INTEGER, settle_month INTEGER, scope TEXT,       -- 별도/연결
    level TEXT,                 -- 감사/검토
    opinion TEXT,               -- 적정/부적정/의견거절/검토결론 미표명/판정불가 등
    opinion_sentence TEXT, matched_rule TEXT, reason_text TEXT,
    auditor TEXT, fs_opinion TEXT, fs_opinion_sentence TEXT,
    biz_auditor TEXT, biz_level TEXT, biz_opinion TEXT,
    biz_compare TEXT,           -- 일치/불일치/비교불가
    biz_diff TEXT,
    api_auditor TEXT, api_fs_opinion TEXT,   -- 정기보고서 주요정보 API 당기 값 (보조)
    final_rcept_no TEXT,        -- 정정 묶음 최종본
    audit_rcept_no TEXT,        -- 감사보고서가 첨부된 공시
    audit_file TEXT, dart_url TEXT, note TEXT, section_text TEXT,
    PRIMARY KEY (corp_code, fiscal_year, settle_month, scope)
);

-- 3단계: 사유 유형 자동 분류 결과. classify 실행 때마다 다시 만든다.
CREATE TABLE IF NOT EXISTS reason_tags (
    corp_code TEXT, fiscal_year INTEGER, settle_month INTEGER, scope TEXT,
    reason_type TEXT, keywords TEXT, evidence TEXT,
    PRIMARY KEY (corp_code, fiscal_year, settle_month, scope, reason_type)
);

-- 화면에서 수정한 사유 유형. 재수집, 재분류해도 지우지 않는다.
CREATE TABLE IF NOT EXISTS reason_overrides (
    corp_code TEXT, fiscal_year INTEGER, settle_month INTEGER, scope TEXT,
    reason_types TEXT,      -- JSON 목록
    memo TEXT, updated_at TEXT,
    PRIMARY KEY (corp_code, fiscal_year, settle_month, scope)
);

-- 정기보고서 주요정보 API (회계감사인의 명칭 및 감사의견) 원자료. 재무제표 감사의견 보조용.
CREATE TABLE IF NOT EXISTS fs_opinion_api (
    corp_code TEXT, bsns_year TEXT, rcept_no TEXT, row_bsns_year TEXT,
    adtor TEXT, adt_opinion TEXT, emphs_matter TEXT, core_adt_matter TEXT, adt_reprt_spcmnt_matter TEXT,
    stlm_dt TEXT,
    PRIMARY KEY (corp_code, bsns_year, row_bsns_year)
);
"""


def connect(path: str) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=120, check_same_thread=False)
    con.execute("PRAGMA journal_mode=WAL")
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con
