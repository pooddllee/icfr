"""화면, HTML 보고서, 엑셀이 함께 쓰는 조회 함수."""
import json

import pandas as pd

from .reasons import load_types, type_names

MARKET = {"Y": "유가증권", "K": "코스닥", "N": "코넥스", "E": "기타(상장폐지 등)"}
TYPE_COUNT_NOTE = "사유 유형별 건수는 복수 집계 기준입니다. 한 건(회사 x 사업연도 x 별도/연결)에 여러 유형이 붙으면 유형마다 1건씩 셉니다."


def opinion_group(level, opinion):
    if opinion == "의견 없음":
        return "의견 없음"
    if opinion == "판정불가" or not level:
        return "판정불가"
    if opinion == "적정":
        return "적정"
    if level == "감사":
        return opinion  # 부적정 / 의견거절
    return "검토 비적정"


def cases(con) -> pd.DataFrame:
    df = pd.read_sql_query("SELECT * FROM icfr_opinions", con)
    if df.empty:
        return df
    tags = pd.read_sql_query("SELECT * FROM reason_tags", con)
    ovr = pd.read_sql_query("SELECT * FROM reason_overrides", con)
    key = ["corp_code", "fiscal_year", "settle_month", "scope"]

    auto_map, ev_map = {}, {}
    for r in tags.itertuples(index=False):
        k = (r.corp_code, r.fiscal_year, r.settle_month, r.scope)
        auto_map.setdefault(k, []).append(r.reason_type)
        ev_map.setdefault(k, {})[r.reason_type] = json.loads(r.evidence)
    keys = list(zip(df.corp_code, df.fiscal_year, df.settle_month, df.scope))
    df["auto_types"] = [auto_map.get(k, []) for k in keys]
    df["evidence"] = [ev_map.get(k, {}) for k in keys]
    if not ovr.empty:
        ovr = ovr.assign(override_types=ovr.reason_types.map(json.loads))[key + ["override_types", "memo", "updated_at"]]
        df = df.merge(ovr, on=key, how="left")
    else:
        df["override_types"], df["memo"], df["updated_at"] = None, None, None

    def listify(x):
        return x if isinstance(x, list) else []

    df["auto_types"] = df["auto_types"].map(listify)
    df["evidence"] = df["evidence"].map(lambda x: x if isinstance(x, dict) else {})
    df["overridden"] = df["override_types"].map(lambda x: isinstance(x, list))
    df["types"] = [o if isinstance(o, list) else a for o, a in zip(df["override_types"], df["auto_types"])]
    order = {n: i for i, n in enumerate(type_names(load_types()))}
    df["types"] = df["types"].map(lambda xs: sorted(xs, key=lambda t: order.get(t, 99)))
    df["market"] = df["corp_cls"].map(lambda c: MARKET.get(c, c))
    df["opinion_group"] = [opinion_group(l, o) for l, o in zip(df["level"], df["opinion"])]
    df["is_adverse"] = ~df["opinion_group"].isin(["적정", "판정불가", "의견 없음"])
    return df.sort_values(["fiscal_year", "corp_name", "scope"], ascending=[False, True, False]).reset_index(drop=True)


def summary_targets(df):
    """연도별 대상 회사 수 (별도 기준 회사 수, 연결 의견이 있는 회사 수)"""
    s = df[df.scope == "별도"].groupby("fiscal_year")["corp_code"].nunique().rename("대상 회사 수(별도)")
    c = df[df.scope == "연결"].groupby("fiscal_year")["corp_code"].nunique().rename("연결 의견 있는 회사 수")
    a = df[(df.scope == "별도") & df.is_adverse].groupby("fiscal_year")["corp_code"].nunique().rename("별도 비적정 회사 수")
    out = pd.concat([s, c, a], axis=1).fillna(0).astype(int).reset_index().rename(columns={"fiscal_year": "사업연도"})
    return out.sort_values("사업연도", ascending=False)


def summary_opinions(df):
    """연도 x 구분 x 인증수준 x 의견 → 회사 수"""
    g = (df.assign(level=df.level.fillna("-"))
         .groupby(["fiscal_year", "scope", "level", "opinion_group", "opinion"])["corp_code"].nunique()
         .rename("회사 수").reset_index())
    g.columns = ["사업연도", "구분", "인증수준", "의견", "의견(세부)", "회사 수"]
    g["구분"] = pd.Categorical(g["구분"], ["별도", "연결"])
    return g.sort_values(["사업연도", "구분", "인증수준", "의견"], ascending=[False, True, True, True])


def summary_types(df):
    """연도 x 사유 유형 → 건수 (복수 집계)"""
    adv = df[df.is_adverse]
    names = type_names(load_types())
    rows = []
    for y, d in adv.groupby("fiscal_year"):
        row = {"사업연도": y, "비적정 건수": len(d)}
        for n in names:
            row[n] = int(sum(n in t for t in d["types"]))
        rows.append(row)
    out = pd.DataFrame(rows, columns=["사업연도", "비적정 건수"] + names)
    return out.sort_values("사업연도", ascending=False)


def company_history(df, corp_code):
    d = df[df.corp_code == corp_code]
    rows = []
    for y, g in d.groupby("fiscal_year"):
        s = g[g.scope == "별도"]
        c = g[g.scope == "연결"]
        f = lambda x, col: x[col].iloc[0] if len(x) else None
        rows.append({
            "사업연도": y,
            "감사인": f(s, "auditor"),
            "별도 내부회계": f"{f(s, 'level') or ''} {f(s, 'opinion') or ''}".strip() or None,
            "연결 내부회계": f"{f(c, 'level') or ''} {f(c, 'opinion') or ''}".strip() or "해당 없음",
            "재무제표 감사의견": f(s, "fs_opinion"),
            "사업보고서 대조": f(s, "biz_compare"),
            "접수번호": f(s, "audit_rcept_no"),
        })
    return pd.DataFrame(rows).sort_values("사업연도", ascending=False)


def unclassified(df):
    return df[df.opinion == "판정불가"]


def no_opinion(df):
    return df[df.opinion == "의견 없음"]


def biz_mismatch(df):
    return df[df.biz_compare.isin(["불일치", "비교불가"])]


def fss_compare(df):
    """금감원 발표 수치(config/fss_reference.yaml)와 이 도구 집계 비교. 별도, 인증수준 '감사' 기준."""
    import yaml
    from .config import ROOT
    ref = yaml.safe_load(open(ROOT / "config" / "fss_reference.yaml", encoding="utf-8"))
    rows = []
    for r in ref:
        y = r["fiscal_year"]
        d = df[(df.fiscal_year == y) & (df.scope == "별도")]
        if d.empty:
            continue
        def cnt(a):
            return {"감사 대상(감사 의견이 있는 회사)": a.corp_code.nunique(),
                    "비적정 합계": a[a.is_adverse].corp_code.nunique(),
                    "의견거절": a[a.opinion == "의견거절"].corp_code.nunique(),
                    "부적정": a[a.opinion == "부적정"].corp_code.nunique()}
        a = d[d.level == "감사"]
        # 금감원은 상장법인 기준. 조회 시점에 기타법인(E)인 회사는 상장폐지 등으로 빠졌을 수 있어 따로 센다
        listed = cnt(a[a.corp_cls != "E"])
        ours = {"감사 대상(감사 의견이 있는 회사)": a.corp_code.nunique(),
                "비적정 합계": a[a.is_adverse].corp_code.nunique(),
                "의견거절": a[a.opinion == "의견거절"].corp_code.nunique(),
                "부적정": a[a.opinion == "부적정"].corp_code.nunique()}
        fss = {"감사 대상(감사 의견이 있는 회사)": r.get("audit_targets"), "비적정 합계": r.get("adverse_total"),
               "의견거절": r.get("disclaimer"), "부적정": r.get("adverse")}
        for k in ours:
            rows.append({"사업연도": y, "항목": k, "금감원": fss[k], "이 도구": ours[k],
                         "차이(도구-금감원)": None if fss[k] is None else ours[k] - fss[k],
                         "이 도구(현재 기타법인 E 제외)": listed[k] if listed else None,
                         "금감원 출처": r["url"]})
    return pd.DataFrame(rows)
