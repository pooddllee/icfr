"""2단계: 원문에서 내부회계 의견 추출과 판정.

원문 XML의 목차 제목(TITLE)으로 구간을 나눈다.
- 감사보고서/연결감사보고서 파일: "내부회계관리제도 감사 또는 검토의견" 구간, "독립된 감사인의 감사보고서" 구간
- 사업보고서 파일: "내부통제에 관한 사항" 구간
판정은 config/opinion_rules.yaml 규칙으로만 한다. 규칙에 맞지 않으면 판정불가.
"""
import html
import re
import zipfile
from pathlib import Path

import yaml

from .collect import decode
from .config import ROOT

DART_URL = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo={}"


def load_rules(path=None):
    p = Path(path) if path else ROOT / "config" / "opinion_rules.yaml"
    with open(p, encoding="utf-8") as f:
        return yaml.safe_load(f)


# 텍스트 도구 -----------------------------------------------------------------
def plain(xml: str) -> str:
    t = re.sub(r"<[^>]+>", " ", xml)
    return re.sub(r"\s+", " ", html.unescape(t)).strip()


class Text:
    """원문 텍스트와 공백 제거본. 공백 제거본에서 찾은 위치를 원문 위치로 바꿀 수 있다."""

    def __init__(self, text: str):
        self.text = text
        idx = [i for i, ch in enumerate(text) if not ch.isspace()]
        self.ns = "".join(text[i] for i in idx)
        self.idx = idx

    def orig(self, ns_pos: int) -> int:
        if ns_pos >= len(self.idx):
            return len(self.text)
        return self.idx[ns_pos]

    def find(self, patterns, start=0):
        """패턴 중 가장 먼저 나오는 위치 (ns 기준). (pos, end, pattern) 또는 None"""
        best = None
        for p in patterns:
            m = re.compile(p).search(self.ns, start)
            if m and (best is None or m.start() < best[0]):
                best = (m.start(), m.end(), p)
        return best


SENT_END = re.compile(r"(다|요)\s*\.(?!\s*목)|(다)(?=\s+(?:\d\)|\(\d\)))")


def sentence_spans(text: str, a: int, b: int):
    """원문 text[a:b]를 문장 단위 (start, end) 목록으로."""
    spans, s = [], a
    for m in SENT_END.finditer(text, a, b):
        spans.append((s, m.end()))
        s = m.end()
    if s < b and text[s:b].strip():
        spans.append((s, b))
    return [(x, y) for x, y in spans if text[x:y].strip()]


def sentence_at(text: str, pos: int, a: int, b: int):
    for x, y in sentence_spans(text, a, b):
        if x <= pos < y:
            return x, y
    return a, b


def squeeze(s: str) -> str:
    return re.sub(r"\s+", "", s)


# XML 구간 ---------------------------------------------------------------------
TITLE_RE = re.compile(r"<TITLE[^>]*>(.*?)</TITLE>", re.S)


def sections(xml: str):
    """[(제목, 구간 XML)] 목록"""
    ms = list(TITLE_RE.finditer(xml))
    out = []
    for i, m in enumerate(ms):
        end = ms[i + 1].start() if i + 1 < len(ms) else len(xml)
        out.append((plain(m.group(1)), xml[m.start():end]))
    return out


def find_section(xml: str, title_patterns):
    for title, seg in sections(xml):
        t = squeeze(title)
        if any(re.fullmatch(p, t) or t == p for p in title_patterns):
            return seg
    return None


# 감사인 ------------------------------------------------------------------------
def merge_spaced(text: str):
    """'안 진 회 계 법 인', '신 우회계법인' 처럼 한 글자씩 띄운 한글을 붙인다."""
    out, buf = [], []
    for t in text.split():
        if len(t) == 1 and re.match(r"[가-힣]", t):
            buf.append(t)
            continue
        if buf and re.match(r"[가-힣]", t):
            out.append("".join(buf) + t); buf = []
            continue
        if buf:
            out.append("".join(buf)); buf = []
        out.append(t)
    if buf:
        out.append("".join(buf))
    return out


def find_auditor(text: str):
    """텍스트에서 처음 나오는 'OO회계법인'. 띄어쓴 이름, '회계법인 OO' 형태도 처리."""
    # 글자마다 띄어 쓴 이름: "111한 영 회 계 법 인" → 한영회계법인 (앞 글자가 붙어 있어도 처리)
    # "회 계 법 인 리 안 대표" 처럼 회계법인이 앞에 오는 띄어쓴 이름
    m = re.search(r"회\s+계\s+법\s+인\s+((?:[가-힣]\s+){1,8})대\s*표", text)
    if m and re.search(r"(?:[가-힣]\s+){1,8}회\s+계\s+법\s+인", text[:m.start() + 9]) is None \
            and not re.match(r"대\s*표", m.group(1)):
        return "회계법인 " + re.sub(r"\s+", "", m.group(1))
    m = re.search(r"((?:[가-힣]\s+){1,8})회\s+계\s+법\s+인", text)
    if m:
        name = re.sub(r"\s+", "", m.group(1))
        # 주소나 문장 끝 글자가 이름 앞에 붙은 경우 제거: "4층 정 동", "빌딩 신 우", "니다 현 대"
        if len(name) > 2 and re.match(r"\d층|\d호|\d일|빌딩|니다|타워|센터", text[max(m.start() - 1, 0):m.start() + 1]):
            name = name[1:]
        return name + "회계법인"
    toks = merge_spaced(text)
    for i, t in enumerate(toks):
        if "회계법인" not in t:
            continue
        t2 = re.split(r"[)\]）]", t)[-1]
        t2 = re.sub(r"^[^가-힣A-Za-z]+", "", t2)
        t2 = re.sub(r"(회계법인).*$", r"\1", t2)
        if t2 == "회계법인":
            nxt = toks[i + 1] if i + 1 < len(toks) else ""
            if nxt and not nxt.startswith("대표") and re.match(r"[가-힣A-Za-z]", nxt):
                t2 = f"회계법인 {nxt}"
            elif i > 0:
                t2 = toks[i - 1] + "회계법인"
        return t2
    return None


def norm_auditor(name):
    if not name:
        return ""
    s = squeeze(name)
    s = re.sub(r"\((?:舊|구|前|전)[^)]*\)", "", s)          # "(舊 진일회계법인)" 같은 옛 이름 표기
    s = re.sub(r"^(?:EY|딜로이트|Deloitte|PwC|KPMG)", "", s)  # 글로벌 네트워크 이름
    s = {"대성삼경": "대성"}.get(s.replace("회계법인", ""), s)   # 상호 변경 (대성삼경 → 대성)
    for w in ["주식회사", "(주)", "㈜", "유한책임", "회계법인", "법인"]:
        s = s.replace(w, "")
    return s


# 내부회계 의견 ------------------------------------------------------------------
def classify_icfr(seg_xml: str, rules: dict) -> dict:
    T = Text(plain(seg_xml))
    r = {"level": None, "opinion": "판정불가", "opinion_sentence": None, "matched_rule": None,
         "reason_text": None, "auditor": None, "note": None, "section_text": T.text}

    for lv in rules["level"]:
        if T.find(lv["patterns"]):
            r["level"] = lv["label"]
            break

    bs = T.find(rules["body_start"])
    body_a = bs[0] if bs else 0

    if r["level"] is None:
        r["note"] = "인증수준 문구 없음"
        return r

    hit = None
    for op in rules["opinions"][r["level"]]:
        h = T.find(op["patterns"], body_a)
        if h:
            hit = (op["label"], h)
            break
    if not hit:
        r["note"] = "의견 문구가 규칙에 없음"
        if ".jpg" in T.text and not bs:
            r["note"] = "보고서 본문이 이미지 파일이라 글자를 읽을 수 없음"
        be = T.find(rules["body_end"], body_a)
        a, b = T.orig(body_a), T.orig(be[0]) if be else len(T.text)
        r["opinion_sentence"] = T.text[a:b][:3000]
        r["auditor"] = find_auditor(T.text[a:])
        return r

    label, (p, pe, pat) = hit
    r["opinion"], r["matched_rule"] = label, pat
    be = T.find(rules["body_end"], pe)
    body_b = be[0] if be else len(T.ns)
    a, b = T.orig(body_a), T.orig(body_b)
    sx, sy = sentence_at(T.text, T.orig(p), a, b)
    r["opinion_sentence"] = T.text[sx:sy].strip()
    sig = T.orig(body_b)
    r["auditor"] = find_auditor(T.text[max(sig - 60, 0):sig + 200]) or find_auditor(T.text[a:])

    rng = rules.get("reason_range", {}).get(label)
    if rng:
        # 시작 문구는 의견 문장 뒤에서 먼저 찾는다 (감사: 근거 단락 제목). 없으면 본문 처음부터 (검토: 경영진 인용 뒤)
        st = T.find(rng["start"], pe) or T.find(rng["start"], body_a)
        ra = T.orig(st[0]) if st else a
        if st:  # 시작 문구가 있는 문장 다음부터
            ra = sentence_at(T.text, ra, a, b)[1]
        en = T.find(rng["end"], st[1] if st else body_a)
        rb = T.orig(en[0]) if en and en[0] < body_b else b
        if en and en[0] < body_b:
            rb = sentence_at(T.text, rb, a, b)[0]
        keep = []
        bp = [re.compile(x) for x in rules.get("boilerplate_prefix", [])]
        for x, y in sentence_spans(T.text, ra, rb):
            s = T.text[x:y].strip()
            if (x, y) == (sx, sy) or any(q.match(squeeze(s)) for q in bp):
                continue
            keep.append(s)
        # 사유가 의견 문장 안에만 있는 경우(예: "… 수행되지 아니한 중요한 취약점이 발견되었습니다") 의견 문장을 사유로 쓴다
        r["reason_text"] = " ".join(keep) or r.get("opinion_sentence") or None
        if not keep:
            r["note"] = "사유 원문 범위를 찾지 못함"
    return r


# 재무제표 감사의견 -----------------------------------------------------------------
def fs_auditor(xml: str):
    seg = find_section(xml, ["독립된감사인의감사보고서"])
    if not seg:
        return None
    t = plain(seg)
    return find_auditor(t[-1500:])


def fs_opinion(xml: str, rules: dict):
    seg = find_section(xml, ["독립된감사인의감사보고서"])
    if not seg:
        return None, None
    T = Text(plain(seg))
    heads = rules["fs_opinion_headings"]
    pats = [f"{h}(?=우리는)" for h in heads]
    h = T.find(pats)
    if not h:
        return None, None
    head = re.sub(r"\(\?=.*$", "", h[2])
    sx, sy = sentence_at(T.text, T.orig(h[1]), 0, len(T.text))
    # 의견 문장: 제목 뒤에서 처음 나오는 '우리의 의견으로는' 또는 의견 미표명 문장. 없으면 제목 문장.
    o = T.find(["우리의의견으로는", "의견을표명하지않습니다", "의견을표명하지아니합니다"], h[1])
    if o and o[0] - h[1] < 3000:
        ox, oy = sentence_at(T.text, T.orig(o[0]), 0, len(T.text))
        return heads[head], T.text[ox:oy].strip()
    return heads[head], T.text[max(sx, T.orig(h[0])):sy].strip()


# 사업보고서 내부통제 표 ---------------------------------------------------------------
CELL_RE = re.compile(r"<(TD|TE|TH|TU)[^>]*>(.*?)</\1>", re.S)


def _rows(tbl):
    out = []
    for tr in re.findall(r"<TR[^>]*>.*?</TR>", tbl, re.S):
        cells = [plain(c[1]) for c in CELL_RE.findall(tr)]
        if cells:
            out.append(cells)
    return out


def business_report_icfr(xml: str):
    """사업보고서 '내부통제에 관한 사항'의 감사인 의견 표에서 당기 행.
    표 머리글로 열 위치를 찾는다. 당기 행은 '당기'가 들어간 사업연도, 없으면 표의 첫 사업연도.
    반환: ({'별도': {...}, '연결': {...}}, 구간 원문, 실패 사유)"""
    seg = find_section(xml, ["2\\.내부통제에관한사항", "내부통제에관한사항"])
    if not seg:
        return {}, None, "구간 없음"
    found = {}
    for tm in re.finditer(r"<TABLE[^>]*>.*?</TABLE>", seg, re.S):
        tbl = tm.group(0)
        before = squeeze(plain(seg[max(0, tm.start() - 400):tm.start()]))[-40:]
        rows = _rows(tbl)
        hi = next((i for i, r in enumerate(rows) if any(squeeze(c) in ("감사인", "회계감사인") for c in r)
                   and any(("감사의견" in squeeze(c) or "검토결론" in squeeze(c) or "검토의견" in squeeze(c)) for c in r)), None)
        if hi is None:
            continue
        head = [squeeze(c) for c in rows[hi]]
        col = lambda *names: next((i for i, h in enumerate(head) if any(n in h for n in names)), None)
        c_year, c_kind, c_aud = col("사업연도"), col("구분"), col("감사인", "회계감사인")
        c_lv, c_op = col("유형"), col("감사의견", "검토결론", "검토의견")
        blocks, period = [], None
        for r in rows[hi + 1:]:
            if len(r) == len(head):
                period = r[c_year] if c_year is not None else period
                blocks.append([period, r])
            elif len(r) == len(head) - 1 and c_year == 0 and period:
                blocks.append([period, [period] + r])
        if not blocks:
            continue
        periods = []
        for p_, _ in blocks:
            if p_ not in periods:
                periods.append(p_)
        cur = next((p_ for p_ in periods if "당기" in (p_ or "")), periods[0])
        out = {}
        for p_, r in blocks:
            if p_ != cur:
                continue
            g = lambda i: r[i] if i is not None and i < len(r) else None
            rec = {"period": p_, "auditor": g(c_aud), "level": g(c_lv), "opinion": g(c_op)}
            if c_kind is not None:
                kind = squeeze(r[c_kind])
                scope = "연결" if kind.startswith("연결") else ("별도" if "내부회계" in kind else None)
                if scope:
                    out[scope] = rec
            elif c_lv is None and "검토의견" in head[c_op] and "감사의견" not in head[c_op]:
                out["별도"] = rec | {"level": "검토"}
            elif "연결기준" in before or "별도기준" in before:  # 연결기준 표, 별도기준 표가 따로 있는 양식
                out["연결" if before.rfind("연결기준") > before.rfind("별도기준") else "별도"] = rec
            else:  # 구분 열이 없는 양식: 한 칸에 (별도 …)(연결 …)를 함께 적음
                op = rec["opinion"] or ""
                m = re.search(r"\(\s*연결", op)
                if m:
                    out["별도"] = rec | {"opinion": op[:m.start()]}
                    out["연결"] = rec | {"opinion": op[m.start():]}
                else:
                    out["별도"] = rec
        for k, v in out.items():
            found.setdefault(k, v)
    if found:
        return found, plain(seg)[:4000], None
    return {}, plain(seg)[:4000], "감사인 의견 표 없음"


def business_report_sentence(section_text: str, rules):
    """표가 없을 때: '감사인'이 들어 있고 의견 문구가 맞는 첫 문장. 당기 기재가 먼저 나온다고 가정한다."""
    if not section_text:
        return None
    for x, y in sentence_spans(section_text, 0, len(section_text)):
        sent = section_text[x:y].strip()
        ns = squeeze(sent)
        if "감사인" not in ns or biz_class(sent, rules) is None:
            continue
        level = "검토" if re.search(r"검토를|검토결과|검토하였", ns) else ("감사" if re.search(r"감사하였|감사결과", ns) else None)
        return {"auditor": find_auditor(sent), "level": level, "opinion": sent, "source": "문장"}
    return None


def biz_class(text, rules):
    """사업보고서 기재 문구를 적정/비적정으로. 의견 판정 규칙을 먼저 쓰고, 없으면 business_report_opinion."""
    s = squeeze(text or "")
    if not s or s in ("-", "－"):
        return None
    for lv in ("감사", "검토"):
        for op in rules["opinions"][lv]:
            if any(re.search(p, s) for p in op["patterns"]):
                return "적정" if op["label"] == "적정" else "비적정"
    m = rules["business_report_opinion"]
    if any(p in s for p in m["비적정"]):
        return "비적정"
    if any(p in s for p in m["적정"]):
        return "적정"
    return None


# 회사-연도 처리 ------------------------------------------------------------------
def read_member(path, doc_name_like, con, rcept_no):
    row = con.execute("SELECT file_name FROM document_files WHERE rcept_no=? AND doc_name=?",
                      (rcept_no, doc_name_like)).fetchone()
    if not row:
        return None, None
    with zipfile.ZipFile(path) as z:
        return decode(z.read(row["file_name"])), row["file_name"]


def process_group(con, group_key: str, rules: dict):
    """정정 묶음 하나(회사 x 결산기 사업보고서)를 처리해 icfr_opinions 행 목록을 돌려준다."""
    fl = con.execute(
        """SELECT f.*, d.path FROM filings f LEFT JOIN documents d USING(rcept_no)
           WHERE f.group_key=? AND f.withdrawn=0 ORDER BY f.rcept_dt DESC, f.rcept_no DESC""",
        (group_key,)).fetchall()
    if not fl:
        return []
    final = fl[0]

    def latest_with(doc_name):
        for f in fl:
            if f["path"] and con.execute("SELECT 1 FROM document_files WHERE rcept_no=? AND doc_name=?",
                                         (f["rcept_no"], doc_name)).fetchone():
                return f
        return None

    # 사업보고서 기재 (최종본)
    biz = {}
    biz_note = None
    if final["path"]:
        bxml, _ = read_member(final["path"], "사업보고서", con, final["rcept_no"])
        if bxml:
            biz, btext, biz_note = business_report_icfr(bxml)
            if not biz:
                sent = business_report_sentence(btext, rules)
                if sent:
                    biz = {"별도": sent}
                    biz_note = None

    rows = []
    for scope, doc_name in (("별도", "감사보고서"), ("연결", "연결감사보고서")):
        f = latest_with(doc_name)
        if not f:
            if scope == "별도":
                rows.append(base_row(final, scope, None, None) | {"opinion": "의견 없음", "note": "공시 원문에 감사보고서 첨부 없음"})
            continue
        xml, fname = read_member(f["path"], doc_name, con, f["rcept_no"])
        seg = find_section(xml, rules["section_titles"][scope])
        if not seg:
            if scope == "별도":
                rows.append(base_row(final, scope, f, fname) | {"opinion": "의견 없음",
                                                               "note": "감사보고서에 내부회계 의견 구간 없음"})
            continue  # 연결 내부회계 의견이 없는 회사
        r = classify_icfr(seg, rules)
        fo, fs = fs_opinion(xml, rules)
        row = base_row(final, scope, f, fname) | {k: r[k] for k in (
            "level", "opinion", "opinion_sentence", "matched_rule", "reason_text", "auditor", "note", "section_text")}
        row["fs_opinion"], row["fs_opinion_sentence"] = fo, fs
        if not row["auditor"]:
            row["auditor"] = fs_auditor(xml)
            if row["auditor"]:
                row["note"] = ((row["note"] or "") + " 감사인명은 재무제표 감사보고서 서명에서 가져옴").strip()
        api = api_fs(con, final["corp_code"], final["fiscal_year"])
        if api:
            row["api_auditor"], row["api_fs_opinion"] = api
        b = biz.get(scope)
        if b:
            row.update(biz_auditor=b["auditor"], biz_level=b["level"], biz_opinion=b["opinion"])
            row["biz_compare"], row["biz_diff"] = compare(row, b, rules)
            if b.get("source") == "문장":
                row["biz_diff"] = ((row["biz_diff"] or "") + " (사업보고서에 표가 없어 문장에서 추출)").strip()
        else:
            row["biz_compare"], row["biz_diff"] = "비교불가", biz_note or "사업보고서 표에 해당 행 없음"
        rows.append(row)
    return rows


def api_fs(con, corp_code, year):
    """정기보고서 주요정보 API의 당기 행 (감사인, 감사의견). 당기 표시가 없으면 기수가 가장 큰 행."""
    rows = con.execute("SELECT row_bsns_year, adtor, adt_opinion FROM fs_opinion_api WHERE corp_code=? AND bsns_year=?",
                       (corp_code, str(year))).fetchall()
    if not rows:
        return None
    cur = [r for r in rows if "당기" in (r[0] or "")]
    if not cur:
        num = lambda r: int(m.group(1)) if (m := re.search(r"(\d+)", r[0] or "")) else -1
        cur = [max(rows, key=num)]
    r = cur[0]
    return (r[1], r[2])


def base_row(final, scope, f, fname):
    return {
        "corp_code": final["corp_code"], "corp_name": final["corp_name"], "stock_code": final["stock_code"],
        "corp_cls": final["corp_cls"], "fiscal_year": final["fiscal_year"], "settle_month": final["settle_month"],
        "scope": scope, "final_rcept_no": final["rcept_no"],
        "audit_rcept_no": f["rcept_no"] if f else None, "audit_file": fname,
        "dart_url": DART_URL.format(f["rcept_no"] if f else final["rcept_no"]),
    }


def compare(row, b, rules):
    diffs = []
    if row["opinion"] == "판정불가":
        return "비교불가", "감사보고서 판정불가"
    ours = "적정" if row["opinion"] == "적정" else "비적정"
    theirs = biz_class(b["opinion"], rules)
    if theirs is None:
        diffs.append(f"사업보고서 의견 문구 분류 못함({b['opinion']})")
    elif theirs != ours:
        diffs.append(f"의견: 감사보고서 {row['opinion']} / 사업보고서 {b['opinion']}")
    if b.get("level") and squeeze(b["level"]) not in ("-",) and row["level"] and row["level"] not in b["level"]:
        diffs.append(f"인증수준: 감사보고서 {row['level']} / 사업보고서 {b['level']}")
    # 사업보고서 감사인 칸에 날짜나 사람 이름이 들어간 경우(표 열 밀림)는 비교하지 않는다
    if row["auditor"] and b["auditor"] and "회계법인" in b["auditor"] and norm_auditor(row["auditor"]) != norm_auditor(b["auditor"]):
        diffs.append(f"감사인: 감사보고서 {row['auditor']} / 사업보고서 {b['auditor']}")
    if any("분류 못함" in d for d in diffs) and len(diffs) == 1:
        return "비교불가", diffs[0]
    return ("불일치", "; ".join(diffs)) if diffs else ("일치", None)
