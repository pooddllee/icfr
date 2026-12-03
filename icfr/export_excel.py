"""엑셀 내보내기: 사례 목록과 요약표를 시트별로.

서식 규칙
- 테두리: 검정 기본선(thin)
- 셀 색 채우기, 컬러 글씨 없음
- 한글은 맑은 고딕, 숫자와 영문은 Calibri (한 셀 안에 섞이면 글자 단위로 나눠 지정)
- 셀 병합 없음, 자동 줄바꿈
- 작성일, 초안 등 메모성 문구 없음
"""
import re
import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.styles import Alignment, Border, Font, Side

from . import views

KO_FONT, EN_FONT = "맑은 고딕", "Calibri"
SIZE = 10
BLACK = Side(style="thin", color="000000")
BORDER = Border(left=BLACK, right=BLACK, top=BLACK, bottom=BLACK)
ALIGN = Alignment(wrap_text=True, vertical="top")
HANGUL = re.compile(r"[ᄀ-ᇿ㄰-㆏가-힣]+")
EXCEL_MAX = 32767


def _runs(text: str):
    """한글 구간과 그 밖 구간으로 나눈다. 공백은 앞 구간에 붙인다."""
    out, pos = [], 0
    for m in HANGUL.finditer(text):
        if m.start() > pos:
            out.append((text[pos:m.start()], False))
        out.append((m.group(0), True))
        pos = m.end()
    if pos < len(text):
        out.append((text[pos:], False))
    merged = []
    for t, ko in out:
        if merged and (t.isspace() or merged[-1][1] == ko):
            merged[-1] = (merged[-1][0] + t, merged[-1][1])
        else:
            merged.append((t, ko))
    return merged


def write_cell(ws, row, col, value, bold=False):
    c = ws.cell(row=row, column=col)
    if value is None or (isinstance(value, float) and value != value):
        value = ""
    if isinstance(value, (list, tuple)):
        value = ", ".join(map(str, value))
    if isinstance(value, str):
        if len(value) > EXCEL_MAX:
            print(f"경고: {ws.title} {row}행 {col}열 글자 수가 엑셀 한도를 넘어 잘림", file=sys.stderr)
            value = value[:EXCEL_MAX]
        runs = _runs(value)
        if len(runs) > 1:
            c.value = CellRichText([TextBlock(InlineFont(rFont=KO_FONT if ko else EN_FONT, sz=SIZE, b=bold or None), t)
                                    for t, ko in runs])
            c.font = Font(name=KO_FONT, size=SIZE, bold=bold)
        else:
            c.value = value
            c.font = Font(name=KO_FONT if runs and runs[0][1] else EN_FONT, size=SIZE, bold=bold)
    else:
        c.value = value
        c.font = Font(name=EN_FONT, size=SIZE, bold=bold)
    c.border = BORDER
    c.alignment = ALIGN


def write_sheet(wb, title, df, widths=None):
    ws = wb.create_sheet(title)
    cols = list(df.columns)
    for j, h in enumerate(cols, 1):
        write_cell(ws, 1, j, str(h), bold=True)
    for i, rec in enumerate(df.itertuples(index=False), 2):
        for j, v in enumerate(rec, 1):
            write_cell(ws, i, j, v)
    for j, h in enumerate(cols, 1):
        w = (widths or {}).get(h)
        if w is None:
            sample = [len(str(h))] + [len(str(v)) for v in df[h].head(200)]
            w = min(max(sample) + 2, 40)
        ws.column_dimensions[ws.cell(row=1, column=j).column_letter].width = w
    ws.freeze_panes = "A2"
    return ws


def case_table(df):
    t = df.copy()
    t["사유 유형"] = t["types"].map(lambda xs: ", ".join(xs))
    t["유형 수정 여부"] = t["overridden"].map(lambda b: "수정" if b else "")
    t["사유 유형 근거 문장"] = t["evidence"].map(
        lambda d: "\n".join(f"[{k}] " + " / ".join(v) for k, v in d.items() if v))
    cols = {
        "fiscal_year": "사업연도", "corp_name": "회사명", "corp_code": "고유번호", "stock_code": "종목코드",
        "market": "시장", "settle_month": "결산월", "scope": "별도/연결", "auditor": "감사인", "level": "인증수준",
        "opinion_group": "의견", "opinion": "의견(세부)", "opinion_sentence": "내부회계 의견 원문",
        "reason_text": "비적정 사유 원문", "사유 유형": "사유 유형", "유형 수정 여부": "유형 수정 여부",
        "사유 유형 근거 문장": "사유 유형 근거 문장", "fs_opinion": "재무제표 감사의견",
        "biz_compare": "사업보고서 대조", "biz_diff": "대조 내용", "audit_rcept_no": "접수번호(감사보고서 첨부)",
        "final_rcept_no": "접수번호(최종 사업보고서)", "dart_url": "원문 링크", "note": "비고",
    }
    return t[list(cols)].rename(columns=cols)


def build(con, settings) -> str:
    df = views.cases(con)
    out = Path(settings["paths"]["db"]).parent.parent / "output" / "icfr_cases.xlsx"
    out.parent.mkdir(exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)
    wide = {"내부회계 의견 원문": 60, "비적정 사유 원문": 80, "사유 유형 근거 문장": 60, "대조 내용": 40, "원문 링크": 30}
    write_sheet(wb, "사례목록", case_table(df), wide)
    write_sheet(wb, "비적정사례", case_table(df[df.is_adverse]), wide)
    write_sheet(wb, "요약_연도별", views.summary_targets(df))
    write_sheet(wb, "요약_의견별", views.summary_opinions(df).astype({"구분": str}))
    ts = views.summary_types(df)
    write_sheet(wb, "요약_사유유형(복수집계)", ts, {c: 14 for c in ts.columns})
    write_sheet(wb, "검증_금감원대조", views.fss_compare(df), {"금감원 출처": 60, "항목": 30})
    write_sheet(wb, "검증_판정불가", case_table(views.unclassified(df)), wide)
    write_sheet(wb, "검증_의견없음", case_table(views.no_opinion(df)), wide)
    write_sheet(wb, "검증_사업보고서대조", case_table(views.biz_mismatch(df)), wide)
    wb.save(out)
    return str(out)
