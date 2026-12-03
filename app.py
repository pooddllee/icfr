"""내부회계관리제도 감사(검토)의견 공시사례 화면.

실행: streamlit run app.py
"""
import streamlit as st

from icfr import views
from icfr.config import load_settings
from icfr.db import connect
from icfr.reasons import delete_override, load_types, save_override, type_names

st.set_page_config(page_title="내부회계 의견 공시사례", layout="wide")
S = load_settings()


con = connect(S["paths"]["db"])
TYPES = type_names(load_types())


def load():
    return views.cases(con)


df = load()
st.title("내부회계관리제도 감사(검토)의견 공시사례")
if df.empty:
    st.warning("추출된 데이터가 없습니다. python -m icfr.cli extract 를 먼저 실행하세요.")
    st.stop()

t_sum, t_search, t_corp, t_check = st.tabs(["요약", "사례 검색", "회사 상세", "검증"])


def op_label(r):
    return f"{r['level'] or ''} {r['opinion']}".strip()


def case_block(r, editable=True, kp=""):
    key = (r["corp_code"], int(r["fiscal_year"]), int(r["settle_month"]), r["scope"])
    head = f"{r['corp_name']} ({r['stock_code']}, {r['market']}) | {r['fiscal_year']} | {r['scope']} | {op_label(r)}"
    if r["types"]:
        head += " | " + ", ".join(r["types"])
    with st.expander(head):
        c1, c2, c3 = st.columns(3)
        c1.write(f"감사인: {r['auditor'] or '-'}")
        c2.write(f"재무제표 감사의견: {r['fs_opinion'] or '-'}")
        c3.markdown(f"[DART 원문 보기]({r['dart_url']}) (접수번호 {r['audit_rcept_no']})")
        st.caption("내부회계 의견 원문")
        st.text(r["opinion_sentence"] or "")
        if r["reason_text"]:
            st.caption("비적정 사유 원문")
            st.text(r["reason_text"])
            ev = r["evidence"] or {}
            if any(ev.values()):
                st.caption("유형 분류 근거 문장 (자동 분류)")
                for k, v in ev.items():
                    if v:
                        st.text(f"[{k}]\n" + "\n".join(v))
            if editable:
                st.caption(f"자동 분류: {', '.join(r['auto_types']) or '없음'}"
                           + (f" | 수정 저장됨 ({r['updated_at']})" if r["overridden"] else ""))
                sel = st.multiselect("사유 유형 (수정하면 별도 저장되어 재수집 후에도 유지됩니다)", TYPES,
                                     default=[t for t in r["types"] if t in TYPES], key=f"{kp}ms{key}")
                memo = st.text_input("메모", value=r["memo"] if isinstance(r["memo"], str) else "", key=f"{kp}mm{key}")
                b1, b2 = st.columns(2)
                if b1.button("유형 저장", key=f"{kp}sv{key}"):
                    save_override(con, key, sel, memo or None)
                    st.success("저장했습니다.")
                    st.rerun()
                if r["overridden"] and b2.button("자동 분류로 되돌리기", key=f"{kp}rv{key}"):
                    delete_override(con, key)
                    st.rerun()


with t_sum:
    st.subheader("연도별 대상 회사 수")
    st.dataframe(views.summary_targets(df), hide_index=True)
    st.subheader("의견별 회사 수")
    st.dataframe(views.summary_opinions(df), hide_index=True)
    st.subheader("비적정 사유 유형별 건수")
    st.caption(views.TYPE_COUNT_NOTE)
    st.dataframe(views.summary_types(df), hide_index=True)

with t_search:
    c = st.columns(6)
    years = c[0].multiselect("사업연도", sorted(df.fiscal_year.unique(), reverse=True), placeholder="전체")
    markets = c[1].multiselect("시장", sorted(df.market.dropna().unique()), placeholder="전체")
    scope = c[2].multiselect("별도/연결", ["별도", "연결"], placeholder="전체")
    ops = c[3].multiselect("의견", sorted(df.opinion_group.unique()), placeholder="전체")
    types = c[4].multiselect("사유 유형", TYPES, placeholder="전체")
    auds = c[5].multiselect("감사인", sorted(df.auditor.dropna().unique()), placeholder="전체")
    kw = st.text_input("키워드 (회사명, 종목코드, 의견 원문, 사유 원문)")
    d = df
    if years: d = d[d.fiscal_year.isin(years)]
    if markets: d = d[d.market.isin(markets)]
    if scope: d = d[d.scope.isin(scope)]
    if ops: d = d[d.opinion_group.isin(ops)]
    if types: d = d[d.types.map(lambda xs: any(t in xs for t in types))]
    if auds: d = d[d.auditor.isin(auds)]
    if kw:
        d = d[d[["corp_name", "stock_code", "opinion_sentence", "reason_text"]].fillna("")
              .apply(lambda r: any(kw in x for x in r), axis=1)]
    st.write(f"검색 결과 {len(d)}건 (회사 x 사업연도 x 별도/연결)")
    for _, r in d.head(200).iterrows():
        case_block(r, kp="s")
    if len(d) > 200:
        st.info("앞의 200건만 표시합니다. 조건을 좁혀 주세요.")

with t_corp:
    opts = (df.corp_name + " (" + df.stock_code.fillna("") + ")").drop_duplicates().sort_values().tolist()
    pick = st.selectbox("회사 선택", [""] + opts)
    if pick:
        code = df.loc[(df.corp_name + " (" + df.stock_code.fillna("") + ")") == pick, "corp_code"].iloc[0]
        st.dataframe(views.company_history(df, code), hide_index=True)
        for _, r in df[df.corp_code == code].iterrows():
            case_block(r, kp="c")

with t_check:
    st.subheader("금감원 발표 수치와 비교")
    st.caption("별도 기준, 인증수준이 감사인 회사. 금감원 분석대상은 직전 사업연도말 자산 1천억원 이상 상장법인(코넥스 포함)입니다.")
    st.dataframe(views.fss_compare(df), hide_index=True, column_config={"금감원 출처": st.column_config.LinkColumn()})
    un = views.unclassified(df)
    st.subheader(f"판정불가 ({len(un)}건)")
    st.caption("config/opinion_rules.yaml 규칙에 맞는 문구가 없어 판정하지 못한 건입니다. 원문을 보고 규칙을 추가한 뒤 extract를 다시 실행하세요.")
    for _, r in un.iterrows():
        st.write(f"{r['corp_name']} {r['fiscal_year']} {r['scope']} | 사유: {r['note']} | [DART]({r['dart_url']})")
        st.text(r["opinion_sentence"] or "")
    mm = views.biz_mismatch(df)
    st.subheader(f"감사보고서와 사업보고서 기재 대조 ({len(mm)}건)")
    st.dataframe(mm[["corp_name", "fiscal_year", "scope", "auditor", "level", "opinion", "biz_auditor", "biz_level",
                     "biz_opinion", "biz_compare", "biz_diff", "dart_url"]].rename(columns={
        "corp_name": "회사", "fiscal_year": "사업연도", "scope": "구분", "auditor": "감사인(감사보고서)",
        "level": "인증수준", "opinion": "의견", "biz_auditor": "감사인(사업보고서)", "biz_level": "인증수준(사업보고서)",
        "biz_opinion": "의견(사업보고서)", "biz_compare": "결과", "biz_diff": "내용", "dart_url": "원문"}),
        hide_index=True, column_config={"원문": st.column_config.LinkColumn()})
    st.subheader("엑셀, HTML 내보내기")
    if st.button("엑셀 파일 만들기"):
        from icfr.export_excel import build as bx
        st.success(bx(con, S))
    if st.button("HTML 보고서 만들기"):
        from icfr.report_html import build as bh
        st.success(bh(con, S))
