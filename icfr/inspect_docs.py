"""1단계 점검용: 받은 원문 zip의 파일 구성과 내부회계 의견 단락 위치를 보여준다.
의견 판정은 2단계에서 한다. 여기서는 원문 단락을 잘라 보여주기만 한다.

  python -m icfr.inspect_docs
"""
import html
import re
import zipfile

from .collect import decode
from .config import load_settings
from .db import connect

HEADS = ["내부회계관리제도에 대한 감사의견", "내부회계관리제도에 대한 부적정의견", "내부회계관리제도에 대한 의견거절",
         "내부회계관리제도에 대한 검토의견", "내부회계관리제도 감사의견", "내부회계관리제도 검토의견",
         "내부회계관리제도 감사보고서", "내부회계관리제도 검토보고서"]


def plain(t: str) -> str:
    t = re.sub(r"<[^>]+>", " ", t)
    return html.unescape(re.sub(r"\s+", " ", t))


def snippet(text: str, n=260):
    for h in HEADS:
        i = text.find(h)
        if i >= 0:
            return h, text[i:i + n]
    return None, None


def main():
    s = load_settings()
    con = connect(s["paths"]["db"])
    rows = con.execute(
        """SELECT f.corp_name, f.fiscal_period, f.report_nm, f.rcept_no, f.is_final, d.path, d.status
           FROM filings f JOIN documents d USING(rcept_no) ORDER BY f.corp_name, f.fiscal_period, f.rcept_no""").fetchall()
    for r in rows:
        print(f"\n## {r['corp_name']} {r['fiscal_period']} {r['report_nm']} {r['rcept_no']} 최종본={r['is_final']} 상태={r['status']}")
        if r["status"] != "ok":
            continue
        z = zipfile.ZipFile(r["path"])
        for name in z.namelist():
            raw = decode(z.read(name))
            m = re.search(r"<DOCUMENT-NAME[^>]*>(.*?)</DOCUMENT-NAME>", raw[:5000], re.S)
            t = plain(raw)
            h, sn = snippet(t)
            print(f"  - {name} [{m.group(1).strip() if m else '?'}] {len(raw):,}자 내부회계 단락: {h or '없음'}")
            if sn:
                print(f"      {sn}")


if __name__ == "__main__":
    main()
