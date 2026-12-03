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
    f = sub.add_parser("fetch")
    f.add_argument("--test", action="store_true", help="시험 회사만")
    f.add_argument("--final-only", action="store_true", help="정정 묶음의 최종본만")
    sub.add_parser("status")
    a = ap.parse_args(argv)

    s = load_settings()
    con = connect(s["paths"]["db"])
    dart = Dart(get_api_key(), con, s) if a.cmd != "status" else None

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

        elif a.cmd == "status":
            print("공시목록:", con.execute("SELECT COUNT(*) FROM filings").fetchone()[0])
            for r in con.execute("SELECT status, COUNT(*) n FROM documents GROUP BY status"):
                print(f"원문 {r['status']}: {r['n']}")
            for r in con.execute("SELECT kst_date, COUNT(*) n FROM api_calls GROUP BY kst_date ORDER BY kst_date DESC LIMIT 5"):
                print(f"호출 {r['kst_date']}: {r['n']}")
    except DailyLimitReached as e:
        print(f"일일 호출 한도로 중단: {e}. 내일 같은 명령을 다시 실행하면 이어서 받습니다.")
        sys.exit(2)


if __name__ == "__main__":
    main()
