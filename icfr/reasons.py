"""3단계: 비적정 사유 유형 분류와 수작업 수정."""
import json
import re
from datetime import datetime
from pathlib import Path

import yaml

from .config import ROOT
from .dart import KST
from .extract import sentence_spans, squeeze

KEY = ("corp_code", "fiscal_year", "settle_month", "scope")


def load_types(path=None):
    p = Path(path) if path else ROOT / "config" / "reason_types.yaml"
    with open(p, encoding="utf-8") as f:
        return yaml.safe_load(f)


def type_names(cfg=None):
    cfg = cfg or load_types()
    return [t["name"] for t in cfg["types"]] + [cfg.get("other_label", "기타")]


def classify_text(text: str, cfg: dict):
    """[(유형, [키워드], [근거 문장])]. 해당 없으면 기타."""
    sents = [text[x:y].strip() for x, y in sentence_spans(text, 0, len(text))] if text else []
    out = []
    for t in cfg["types"]:
        pats = [re.compile(k) for k in t["keywords"]]
        exc = [re.compile(k) for k in t.get("exclude", [])]
        kws, ev = [], []
        for s in sents:
            ns = squeeze(s)
            hit = [p.pattern for p in pats if p.search(ns)]
            if not hit:
                continue
            # exclude 문구를 지운 뒤에도 키워드가 남아 있어야 근거로 인정
            ns2 = ns
            for e in exc:
                ns2 = e.sub("", ns2)
            hit = [p.pattern for p in pats if p.search(ns2)]
            if hit:
                kws += [h for h in hit if h not in kws]
                ev.append(s)
        if ev:
            out.append((t["name"], kws, ev))
    if not out and text:
        out.append((cfg.get("other_label", "기타"), [], []))
    return out


def classify_all(con, cfg=None):
    cfg = cfg or load_types()
    con.execute("DELETE FROM reason_tags")
    rows = con.execute(
        "SELECT corp_code, fiscal_year, settle_month, scope, reason_text FROM icfr_opinions "
        "WHERE opinion NOT IN ('적정','판정불가','의견 없음')").fetchall()
    n = 0
    for r in rows:
        for name, kws, ev in classify_text(r["reason_text"] or "", cfg):
            con.execute("INSERT INTO reason_tags VALUES (?,?,?,?,?,?,?)",
                        (r["corp_code"], r["fiscal_year"], r["settle_month"], r["scope"], name,
                         json.dumps(kws, ensure_ascii=False), json.dumps(ev, ensure_ascii=False)))
            n += 1
    con.commit()
    return len(rows), n


def auto_types(con, key):
    return [r[0] for r in con.execute(
        "SELECT reason_type FROM reason_tags WHERE corp_code=? AND fiscal_year=? AND settle_month=? AND scope=?", key)]


def override(con, key):
    r = con.execute("SELECT reason_types, memo, updated_at FROM reason_overrides WHERE corp_code=? AND fiscal_year=? "
                    "AND settle_month=? AND scope=?", key).fetchone()
    return (json.loads(r[0]), r[1], r[2]) if r else None


def save_override(con, key, types: list, memo: str = None):
    con.execute("INSERT OR REPLACE INTO reason_overrides VALUES (?,?,?,?,?,?,?)",
                (*key, json.dumps(types, ensure_ascii=False), memo,
                 datetime.now(KST).isoformat(timespec="seconds")))
    con.commit()


def delete_override(con, key):
    con.execute("DELETE FROM reason_overrides WHERE corp_code=? AND fiscal_year=? AND settle_month=? AND scope=?", key)
    con.commit()
