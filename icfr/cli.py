"""명령줄 실행.

사용 예:
  python -m icfr.cli corpcodes            고유번호 목록 받기
  python -m icfr.cli test-list            시험 회사 공시목록 수집
  python -m icfr.cli fetch --test         시험 회사 원문 받기 (이미 받은 것은 건너뜀)
  python -m icfr.cli status               수집 현황
"""
import argparse
import sys

from .collect import collect_list, fetch_documents, find_corp, load_corp_codes
from .config import get_api_key, load_settings
from .dart import Dart, DailyLimitReached
from .db import connect


def main(argv=None):
    ap = argparse.ArgumentParser(prog="icfr")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("corpcodes"); c.add_argument("--refresh", action="store_true")
    sub.add_parser("test-list")
    sub.add_parser("list")
    fa2 = sub.add_parser("fetch-all")
    fa2.add_argument("--limit", type=int, default=0, help="시험용: 앞의 N건만")
    f = sub.add_parser("fetch")
    f.add_argument("--test", action="store_true", help="시험 회사만")
    f.add_argument("--final-only", action="store_true", help="정정 묶음의 최종본만")
    e = sub.add_parser("extract"); e.add_argument("--test", action="store_true")
    e.add_argument("--downloaded-only", action="store_true", help="원문을 받은 회사만 (수집 중간 결과용)")
    fa = sub.add_parser("fs-api"); fa.add_argument("--test", action="store_true")
    sub.add_parser("review")
    sub.add_parser("classify")
    sub.add_parser("html")
    sub.add_parser("excel")
    sub.add_parser("status")
    a = ap.parse_args(argv)

    s = load_settings()
    con = connect(s["paths"]["db"])
    dart = Dart(get_api_key(), con, s) if a.cmd not in ("status", "extract", "review", "classify", "html", "excel") else None

    try:
        if a.cmd == "corpcodes":
            n = load_corp_codes(dart, con, s["paths"]["corp_cache"], a.refresh)
            listed = con.execute("SELECT COUNT(*) FROM corps WHERE stock_code<>''").fetchone()[0]
            print(f"고유번호 {n}건 저장 (종목코드 있는 회사 {listed}건)")

        elif a.cmd == "test-list":
            for name in s["test_companies"]:
                rows = find_corp(con, name)
                if len(rows) != 1:
                    print(f"[확인 필요] {name}: 일치 {len(rows)}건 {[dict(r) for r in rows]}")
                    continue
                r = rows[0]
                n = collect_list(dart, con, r["corp_code"], s["report_types"], s["fiscal_years"])
                print(f"{r['corp_name']} ({r['corp_code']}, {r['stock_code']}): 목록 {n}건")

        elif a.cmd == "list":
            from datetime import datetime
            from .collect import collect_market_list
            from .dart import KST
            y0 = min(s["fiscal_years"])
            # 결산월이 12월이 아닌 회사도 있어 사업연도 시작 시점부터 조회한다
            bgn, end = f"{y0}0101", datetime.now(KST).strftime("%Y%m%d")
            for m in s["markets"]:
                if m == "E":
                    # 기타법인(E): 조회 시점에 상장폐지된 회사가 여기로 분류된다. 사업보고서만 받고,
                    # 종목코드가 없는 회사(처음부터 비상장)는 지운다.
                    n = collect_market_list(dart, con, m, ["A001"], bgn, end)
                    d = con.execute("DELETE FROM filings WHERE corp_cls='E' AND corp_code IN "
                                    "(SELECT corp_code FROM corps WHERE IFNULL(stock_code,'')='')").rowcount
                    con.commit()
                    print(f"시장 E: 목록 {n}건 중 종목코드 없는 회사 {d}건 제외")
                    continue
                n = collect_market_list(dart, con, m, s["report_types"], bgn, end)
                print(f"시장 {m}: 목록 {n}건")

        elif a.cmd == "fetch-all":
            from .collect import fetch_documents_parallel
            ph = ",".join("?" * len(s["fiscal_years"]))
            mk = ",".join("?" * len(s["markets"]))
            base = (f"FROM filings WHERE withdrawn=0 AND fiscal_year IN ({ph}) AND corp_cls IN ({mk}) "
                    "AND (base_report_nm LIKE '사업보고서 (%' OR base_report_nm LIKE '감사보고서%' OR base_report_nm LIKE '연결감사보고서%')")
            prm = list(s["fiscal_years"]) + list(s["markets"])
            # 1차: [기재정정]은 제외 (시험 결과 기재정정 zip에는 감사보고서가 없었음)
            r1 = [r[0] for r in con.execute(f"SELECT rcept_no {base} AND (amend_tag IS NULL OR amend_tag NOT LIKE '%기재정정%') ORDER BY rcept_no", prm)]
            if a.limit:
                r1 = r1[:a.limit]
            print(f"1차 대상 {len(r1)}건")
            print(fetch_documents_parallel(dart, con, s["paths"]["doc_cache"], r1, s["api"].get("workers", 5)))
            if not a.limit:
                # 2차: 받은 공시 중 감사보고서가 하나도 없는 묶음은 나머지 공시도 받는다
                r2 = [r[0] for r in con.execute(f"""SELECT rcept_no {base} AND group_key IN (
                        SELECT f.group_key FROM filings f WHERE f.fiscal_year IN ({ph}) GROUP BY f.group_key
                        HAVING SUM(EXISTS(SELECT 1 FROM document_files d WHERE d.rcept_no=f.rcept_no AND d.doc_name='감사보고서'))=0)
                        ORDER BY rcept_no""", prm + list(s["fiscal_years"]))]
                print(f"2차 대상(감사보고서 미확보 묶음의 나머지 공시) {len(r2)}건")
                print(fetch_documents_parallel(dart, con, s["paths"]["doc_cache"], r2, s["api"].get("workers", 5)))

        elif a.cmd == "fetch":
            q = ("SELECT f.rcept_no FROM filings f WHERE f.withdrawn=0 AND f.fiscal_year IN ({})"
                 " AND (f.base_report_nm LIKE '사업보고서 (%' OR f.base_report_nm LIKE '감사보고서%'"
                 " OR f.base_report_nm LIKE '연결감사보고서%')").format(
                ",".join("?" * len(s["fiscal_years"])))
            params = list(s["fiscal_years"])
            if a.final_only:
                q += " AND f.is_final=1"
            if a.test:
                codes = [r["corp_code"] for n in s["test_companies"] for r in find_corp(con, n)]
                q += " AND f.corp_code IN ({})".format(",".join("?" * len(codes)))
                params += codes
            rnos = [r[0] for r in con.execute(q + " ORDER BY f.rcept_no", params)]
            st = fetch_documents(dart, con, s["paths"]["doc_cache"], rnos)
            print(st)

        elif a.cmd == "extract":
            from .extract import load_rules, process_group
            rules = load_rules()
            groups = target_groups(con, s, a.test)
            if a.downloaded_only:
                ok = {r[0] for r in con.execute("SELECT DISTINCT f.group_key FROM filings f JOIN documents d USING(rcept_no) WHERE d.status='ok'")}
                groups = [g for g in groups if g in ok]
            con.execute("DELETE FROM icfr_opinions WHERE corp_code IN (SELECT DISTINCT corp_code FROM filings WHERE group_key IN ({}))".format(",".join("?" * len(groups))), groups)
            n = 0
            errs = []
            for i, g in enumerate(groups, 1):
                try:
                    rows = list(process_group(con, g, rules))
                except Exception as ex:  # 한 회사 오류로 전체가 멈추지 않게
                    errs.append((g, f"{type(ex).__name__}: {ex}"))
                    continue
                for row in rows:
                    cols = ",".join(row)
                    con.execute(f"INSERT OR REPLACE INTO icfr_opinions({cols}) VALUES ({','.join('?' * len(row))})", list(row.values()))
                    n += 1
                print(f"\r추출 {i}/{len(groups)}", end="", file=sys.stderr)
            con.commit()
            print(file=sys.stderr)
            for g, e in errs:
                print(f"[추출 오류] {g}: {e}")
            for r in con.execute("SELECT scope, level, opinion, COUNT(*) n FROM icfr_opinions GROUP BY 1,2,3 ORDER BY 1,2,3"):
                print(f"{r['scope']} {r['level']} {r['opinion']}: {r['n']}")
            print(f"저장 {n}행")

        elif a.cmd == "fs-api":
            groups = target_groups(con, s, a.test)
            done = {(r[0], r[1]) for r in con.execute("SELECT DISTINCT corp_code, bsns_year FROM fs_opinion_api")}
            for g in groups:
                f = con.execute("SELECT corp_code, fiscal_year FROM filings WHERE group_key=? LIMIT 1", (g,)).fetchone()
                key = (f["corp_code"], str(f["fiscal_year"]))
                if key in done:
                    continue
                d = dart.json("accnutAdtorNmNdAdtOpinion.json", corp_code=key[0], bsns_year=key[1], reprt_code="11011")
                for x in d.get("list", []):
                    con.execute("INSERT OR REPLACE INTO fs_opinion_api VALUES (?,?,?,?,?,?,?,?,?,?)",
                                (key[0], key[1], x.get("rcept_no"), x.get("bsns_year"), x.get("adtor"), x.get("adt_opinion"),
                                 x.get("emphs_matter"), x.get("core_adt_matter"), x.get("adt_reprt_spcmnt_matter"), x.get("stlm_dt")))
                con.commit()
                print(key, d.get("status"), len(d.get("list", [])))

        elif a.cmd == "review":
            import csv
            from pathlib import Path
            out = Path(s["paths"]["db"]).parent.parent / "output"
            out.mkdir(exist_ok=True)
            cols = ["corp_name", "stock_code", "corp_cls", "fiscal_year", "scope", "level", "opinion", "auditor",
                    "opinion_sentence", "note", "biz_auditor", "biz_level", "biz_opinion", "biz_compare", "biz_diff",
                    "audit_rcept_no", "final_rcept_no", "dart_url"]
            for name, where in (("판정불가", "opinion='판정불가'"), ("사업보고서대조", "biz_compare<>'일치'")):
                rows = con.execute(f"SELECT {','.join(cols)} FROM icfr_opinions WHERE {where} ORDER BY corp_name, fiscal_year, scope").fetchall()
                p = out / f"검증_{name}.csv"
                with open(p, "w", newline="", encoding="utf-8-sig") as fh:
                    w = csv.writer(fh); w.writerow(cols); w.writerows([list(r) for r in rows])
                print(f"{name} {len(rows)}건 -> {p}")

        elif a.cmd == "classify":
            from .reasons import classify_all
            n, t = classify_all(con)
            print(f"비적정 {n}건 분류, 유형 태그 {t}개")

        elif a.cmd == "html":
            from .report_html import build
            print(build(con, s))

        elif a.cmd == "excel":
            from .export_excel import build
            print(build(con, s))

        elif a.cmd == "status":
            print("공시목록:", con.execute("SELECT COUNT(*) FROM filings").fetchone()[0])
            for r in con.execute("SELECT status, COUNT(*) n FROM documents GROUP BY status"):
                print(f"원문 {r['status']}: {r['n']}")
            for r in con.execute("SELECT kst_date, COUNT(*) n FROM api_calls GROUP BY kst_date ORDER BY kst_date DESC LIMIT 5"):
                print(f"호출 {r['kst_date']}: {r['n']}")
    except DailyLimitReached as e:
        print(f"일일 호출 한도로 중단: {e}. 내일 같은 명령을 다시 실행하면 이어서 받습니다.")
        sys.exit(2)


def target_groups(con, s, test):
    """사업보고서 묶음 + 같은 사업연도 사업보고서가 없는 회사의 별도 제출 감사보고서(F001) 묶음"""
    ph = ",".join("?" * len(s["fiscal_years"]))
    mk = ",".join("?" * len(s["markets"]))
    q = (f"SELECT DISTINCT group_key FROM filings f WHERE fiscal_year IN ({ph}) AND corp_cls IN ({mk}) AND ("
         "base_report_nm LIKE '사업보고서 (%' OR (report_type='F001' AND NOT EXISTS (SELECT 1 FROM filings b "
         "WHERE b.corp_code=f.corp_code AND b.fiscal_year=f.fiscal_year AND b.base_report_nm LIKE '사업보고서 (%')))")
    params = list(s["fiscal_years"]) + list(s["markets"])
    if test:
        codes = [r["corp_code"] for n in s["test_companies"] for r in find_corp(con, n)]
        q += " AND corp_code IN ({})".format(",".join("?" * len(codes)))
        params += codes
    return [r[0] for r in con.execute(q + " ORDER BY group_key", params)]


if __name__ == "__main__":
    main()
