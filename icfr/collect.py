"""1단계: 고유번호, 공시목록, 원문 캐시."""
import io
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime
from pathlib import Path

from .dart import KST, Dart, DartError, DailyLimitReached

AMEND_RE = re.compile(r"^\s*\[([^\]]+)\]\s*")
PERIOD_RE = re.compile(r"\((\d{4})\.(\d{2})\)")


# 고유번호 ----------------------------------------------------------------
def load_corp_codes(dart: Dart, con, cache_path: str, refresh: bool = False) -> int:
    p = Path(cache_path)
    if refresh or not p.exists():
        data = dart.binary("corpCode.xml")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    z = zipfile.ZipFile(p)
    root = ET.fromstring(z.read(z.namelist()[0]))
    rows = []
    for el in root.iter("list"):
        g = lambda t: (el.findtext(t) or "").strip()
        rows.append((g("corp_code"), g("corp_name"), g("stock_code"), g("modify_date")))
    con.executemany("INSERT OR REPLACE INTO corps VALUES (?,?,?,?)", rows)
    con.commit()
    return len(rows)


def find_corp(con, name_or_code: str):
    """상장사(종목코드 있음) 중 정확히 일치하는 회사. 여러 건이면 모두 반환."""
    q = name_or_code.strip()
    rows = con.execute(
        "SELECT * FROM corps WHERE stock_code<>'' AND (corp_name=? OR stock_code=? OR corp_code=?)",
        (q, q, q),
    ).fetchall()
    return rows


# 공시목록 ----------------------------------------------------------------
def parse_report_nm(report_nm: str):
    name = report_nm.strip()
    tags = []
    while True:
        m = AMEND_RE.match(name)
        if not m:
            break
        tags.append(m.group(1))
        name = name[m.end():]
    name = re.sub(r"\s+", " ", name).strip()
    m = PERIOD_RE.search(name)
    period = f"{m.group(1)}.{m.group(2)}" if m else None
    return name, ("/".join(tags) or None), period


def collect_list(dart: Dart, con, corp_code: str, report_types, fiscal_years) -> int:
    bgn = f"{min(fiscal_years)}0101"
    end = datetime.now(KST).strftime("%Y%m%d")
    n = 0
    for rt in report_types:
        page = 1
        while True:
            d = dart.list_json(corp_code=corp_code, bgn_de=bgn, end_de=end,
                               pblntf_detail_ty=rt, last_reprt_at="N",
                               page_no=str(page), page_count="100")
            for x in d.get("list", []):
                base, tag, period = parse_report_nm(x["report_nm"])
                fy = int(period[:4]) if period else None
                sm = int(period[5:]) if period else None
                gk = f"{x['corp_code']}|{rt}|{base}"
                con.execute(
                    """INSERT OR REPLACE INTO filings(rcept_no, corp_code, corp_name, stock_code, corp_cls,
                       report_type, report_nm, base_report_nm, amend_tag, fiscal_period, fiscal_year,
                       settle_month, rcept_dt, flr_nm, rm, group_key, withdrawn)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (x["rcept_no"], x["corp_code"], x["corp_name"], x.get("stock_code"), x.get("corp_cls"),
                     rt, x["report_nm"], base, tag, period, fy, sm, x["rcept_dt"], x.get("flr_nm"),
                     x.get("rm"), gk, 1 if "철" in (x.get("rm") or "") else 0),
                )
                n += 1
            con.commit()
            if d.get("status") == "013" or page >= int(d.get("total_page") or 1):
                break
            page += 1
    mark_final(con, corp_code)
    return n


def mark_final(con, corp_code: str):
    """묶음(group_key)마다 철회되지 않은 공시 중 접수일, 접수번호가 가장 늦은 것을 최종본으로 표시."""
    con.execute("UPDATE filings SET is_final=0 WHERE corp_code=?", (corp_code,))
    con.execute(
        """UPDATE filings SET is_final=1 WHERE rcept_no IN (
             SELECT rcept_no FROM (
               SELECT rcept_no, ROW_NUMBER() OVER (PARTITION BY group_key ORDER BY rcept_dt DESC, rcept_no DESC) rn
               FROM filings WHERE corp_code=? AND withdrawn=0) WHERE rn=1)""",
        (corp_code,),
    )
    con.commit()


# 원문 캐시 ---------------------------------------------------------------
def doc_path(cache_dir: str, rcept_no: str) -> Path:
    return Path(cache_dir) / rcept_no[:4] / f"{rcept_no}.zip"


def fetch_documents(dart: Dart, con, cache_dir: str, rcept_nos: list[str]) -> dict:
    """이미 받은 문서(파일 존재 또는 013/014 기록)는 건너뛴다. 한도에 이르면 멈춘다."""
    todo = [r for r in rcept_nos if not _ok_file(con, r)]
    total = len(rcept_nos)
    already = total - len(todo)
    stat = {"전체": total, "이미 받음": already, "새로 받음": 0, "실패": 0, "중단": None}
    for i, rno in enumerate(todo, 1):
        try:
            data = dart.binary("document.xml", rcept_no=rno)
            p = doc_path(cache_dir, rno)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            _record_doc(con, rno, "ok", None, str(p), len(data))
            index_zip(con, rno, data)
            stat["새로 받음"] += 1
        except DartError as e:
            _record_doc(con, rno, e.status, e.message, None, None)
            stat["실패"] += 1
        except DailyLimitReached as e:
            stat["중단"] = str(e)
            break
        print(f"\r원문 {already + i}/{total} (오늘 호출 {dart.calls_today()}건)", end="", file=sys.stderr)
    print(file=sys.stderr)
    return stat


def _ok_file(con, rno):
    r = con.execute("SELECT status, path FROM documents WHERE rcept_no=?", (rno,)).fetchone()
    if r is None:
        return False
    if r["status"] in ("013", "014"):
        return True
    return bool(r["path"]) and Path(r["path"]).exists()


def _record_doc(con, rno, status, message, path, size):
    con.execute("INSERT OR REPLACE INTO documents VALUES (?,?,?,?,?,?)",
                (rno, status, message, path, size, datetime.now(KST).isoformat(timespec="seconds")))
    con.commit()


def decode(b: bytes) -> str:
    for enc in ("utf-8", "cp949"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("utf-8", "ignore")


def index_zip(con, rno: str, data: bytes):
    z = zipfile.ZipFile(io.BytesIO(data))
    for name in z.namelist():
        b = z.read(name)
        m = re.search(r"<DOCUMENT-NAME[^>]*>(.*?)</DOCUMENT-NAME>", decode(b[:5000]), re.S)
        con.execute("INSERT OR REPLACE INTO document_files VALUES (?,?,?,?)",
                    (rno, name, m.group(1).strip() if m else None, len(b)))
    con.commit()
