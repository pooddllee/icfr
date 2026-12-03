"""휴대폰에서도 볼 수 있는 정적 HTML 보고서 (output/report.html).
외부 라이브러리 없이 파일 하나로 동작한다. 데이터는 파일 안에 JSON으로 들어간다."""
import json
from pathlib import Path

from . import views
from .reasons import load_types, type_names


def _records(df):
    keep = ["corp_code", "corp_name", "stock_code", "market", "fiscal_year", "settle_month", "scope", "auditor",
            "level", "opinion_group", "opinion", "opinion_sentence", "reason_text", "types", "overridden", "evidence",
            "fs_opinion", "fs_opinion_sentence", "biz_auditor", "biz_level", "biz_opinion", "biz_compare", "biz_diff",
            "audit_rcept_no", "final_rcept_no", "dart_url", "note"]
    out = []
    for r in df[keep].to_dict("records"):
        out.append({k: (None if (isinstance(v, float) and v != v) else v) for k, v in r.items()})
    return out


def _table(df):
    return {"columns": [str(c) for c in df.columns], "rows": df.astype(object).where(df.notna(), None).values.tolist()}


def build(con, settings) -> str:
    df = views.cases(con)
    data = {
        "cases": _records(df),
        "types": type_names(load_types()),
        "summary": {
            "targets": _table(views.summary_targets(df)),
            "opinions": _table(views.summary_opinions(df).astype({"구분": str})),
            "reason_types": _table(views.summary_types(df)),
        },
        "type_note": views.TYPE_COUNT_NOTE,
        "fss": _table(views.fss_compare(df)),
    }
    js = json.dumps(data, ensure_ascii=False, default=str).replace("</", "<\\/")
    out = Path(settings["paths"]["db"]).parent.parent / "output" / "report.html"
    out.parent.mkdir(exist_ok=True)
    out.write_text(TEMPLATE.replace("__DATA__", js), encoding="utf-8")
    return str(out)


TEMPLATE = r"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>내부회계관리제도 감사(검토)의견 공시사례</title>
<style>
:root{--fg:#1a1a1a;--muted:#666;--line:#d0d0d0;--bg:#fff;--soft:#f5f5f5;--accent:#1f4e8c;--bad:#b3261e}
*{box-sizing:border-box}
body{margin:0;font-family:"Malgun Gothic","Apple SD Gothic Neo","Noto Sans KR",sans-serif;color:var(--fg);background:var(--bg);font-size:15px;line-height:1.5}
header{padding:14px 16px;border-bottom:1px solid var(--line)}
header h1{font-size:18px;margin:0}
nav{display:flex;gap:4px;padding:8px 12px;border-bottom:1px solid var(--line);position:sticky;top:0;background:var(--bg);z-index:2;overflow-x:auto}
nav button{border:1px solid var(--line);background:var(--bg);padding:8px 12px;border-radius:6px;font-size:14px;white-space:nowrap;cursor:pointer}
nav button.on{background:var(--accent);color:#fff;border-color:var(--accent)}
main{padding:12px 16px;max-width:1100px;margin:0 auto}
section{display:none}section.on{display:block}
h2{font-size:16px;margin:18px 0 8px}
.note{color:var(--muted);font-size:13px;margin:4px 0 10px}
.tw{overflow-x:auto;-webkit-overflow-scrolling:touch}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{border:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top;word-break:keep-all}
th{background:var(--soft);white-space:nowrap}
td.n{text-align:right;font-variant-numeric:tabular-nums}
.filters{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px;margin-bottom:10px}
.filters label{font-size:12px;color:var(--muted);display:block}
select,input{width:100%;padding:8px;border:1px solid var(--line);border-radius:6px;font-size:14px;background:#fff}
.card{border:1px solid var(--line);border-radius:8px;padding:10px 12px;margin-bottom:10px}
.card .t{font-weight:600}
.card .m{color:var(--muted);font-size:13px}
.badge{display:inline-block;padding:1px 8px;border-radius:10px;font-size:12px;border:1px solid var(--line);margin:2px 4px 2px 0}
.badge.bad{border-color:var(--bad);color:var(--bad)}
details{margin-top:6px}summary{cursor:pointer;color:var(--accent);font-size:14px}
.q{white-space:pre-wrap;background:var(--soft);padding:8px;border-radius:6px;font-size:13px;margin:6px 0}
a{color:var(--accent)}
.count{font-size:13px;color:var(--muted);margin:6px 0}
</style></head><body>
<header><h1>내부회계관리제도 감사(검토)의견 공시사례</h1>
<div class="note">DART 공시 원문에서 추출한 값입니다. 사유 유형은 키워드 규칙으로 1차 분류한 결과이며, 수정한 건은 "수정" 표시가 붙습니다.</div></header>
<nav id="nav"></nav>
<main>
<section id="s-sum"></section>
<section id="s-search"></section>
<section id="s-corp"></section>
<section id="s-check"></section>
</main>
<script id="data" type="application/json">__DATA__</script>
<script>
const D=JSON.parse(document.getElementById('data').textContent);
const C=D.cases;
const esc=s=>s==null?'':String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const uniq=a=>[...new Set(a.filter(x=>x!=null&&x!==''))];
const tabs=[['s-sum','요약'],['s-search','사례 검색'],['s-corp','회사 상세'],['s-check','검증']];
const nav=document.getElementById('nav');
tabs.forEach(([id,t],i)=>{const b=document.createElement('button');b.textContent=t;b.onclick=()=>show(id);b.dataset.id=id;nav.appendChild(b)});
function show(id){document.querySelectorAll('section').forEach(s=>s.classList.toggle('on',s.id===id));nav.querySelectorAll('button').forEach(b=>b.classList.toggle('on',b.dataset.id===id));window.scrollTo(0,0)}
function table(t){return '<div class="tw"><table><thead><tr>'+t.columns.map(c=>'<th>'+esc(c)+'</th>').join('')+'</tr></thead><tbody>'+
 t.rows.map(r=>'<tr>'+r.map(v=>'<td'+(typeof v==='number'?' class="n"':'')+'>'+esc(v)+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>'}
function opLabel(c){return (c.level?c.level+' ':'')+c.opinion}
function bad(c){return c.opinion_group!=='적정'}

// 요약
document.getElementById('s-sum').innerHTML=
 '<h2>연도별 대상 회사 수</h2>'+table(D.summary.targets)+
 '<h2>의견별 회사 수</h2>'+table(D.summary.opinions)+
 '<h2>비적정 사유 유형별 건수</h2><div class="note">'+esc(D.type_note)+'</div>'+table(D.summary.reason_types);

// 사례 검색
const F=[['year','사업연도',uniq(C.map(c=>c.fiscal_year)).sort().reverse()],['market','시장',uniq(C.map(c=>c.market))],
 ['scope','별도/연결',['별도','연결']],['op','의견',uniq(C.map(c=>c.opinion_group))],['type','사유 유형',D.types],
 ['aud','감사인',uniq(C.map(c=>c.auditor)).sort()]];
document.getElementById('s-search').innerHTML='<div class="filters">'+F.map(([k,l,opts])=>'<div><label>'+l+'</label><select id="f-'+k+'"><option value="">전체</option>'+
 opts.map(o=>'<option>'+esc(o)+'</option>').join('')+'</select></div>').join('')+
 '<div><label>키워드(회사명, 원문)</label><input id="f-kw" type="search" placeholder="예: 특수관계자"></div></div>'+
 '<div class="count" id="cnt"></div><div id="res"></div>';
function card(c){
 const types=(c.types||[]).map(t=>'<span class="badge">'+esc(t)+'</span>').join('');
 let h='<div class="card"><div class="t">'+esc(c.corp_name)+' <span class="m">'+esc(c.stock_code)+' '+esc(c.market)+'</span></div>'+
 '<div class="m">'+c.fiscal_year+' 사업연도 | '+esc(c.scope)+' | 감사인 '+esc(c.auditor)+' | 재무제표 감사의견 '+esc(c.fs_opinion)+'</div>'+
 '<div><span class="badge'+(bad(c)?' bad':'')+'">'+esc(opLabel(c))+'</span>'+types+(c.overridden?'<span class="badge">수정</span>':'')+'</div>'+
 '<details><summary>내부회계 의견 원문</summary><div class="q">'+esc(c.opinion_sentence)+'</div></details>';
 if(c.reason_text){h+='<details><summary>비적정 사유 원문</summary><div class="q">'+esc(c.reason_text)+'</div></details>';
  const ev=c.evidence||{};const ks=Object.keys(ev).filter(k=>ev[k]&&ev[k].length);
  if(ks.length) h+='<details><summary>유형 분류 근거 문장</summary>'+ks.map(k=>'<div class="q"><b>'+esc(k)+'</b>\n'+ev[k].map(esc).join('\n')+'</div>').join('')+'</details>';}
 h+='<div class="m" style="margin-top:6px">접수번호 '+esc(c.audit_rcept_no)+' | <a href="'+esc(c.dart_url)+'" target="_blank" rel="noopener">DART 원문 보기</a></div></div>';
 return h}
function run(){
 const v=k=>document.getElementById('f-'+k).value;const kw=v('kw').trim();
 const r=C.filter(c=>(!v('year')||String(c.fiscal_year)===v('year'))&&(!v('market')||c.market===v('market'))&&(!v('scope')||c.scope===v('scope'))&&
  (!v('op')||c.opinion_group===v('op'))&&(!v('type')||(c.types||[]).includes(v('type')))&&(!v('aud')||c.auditor===v('aud'))&&
  (!kw||[c.corp_name,c.stock_code,c.opinion_sentence,c.reason_text].some(x=>x&&x.includes(kw))));
 document.getElementById('cnt').textContent='검색 결과 '+r.length+'건 (회사 x 사업연도 x 별도/연결)';
 document.getElementById('res').innerHTML=r.slice(0,300).map(card).join('')+(r.length>300?'<div class="note">앞의 300건만 표시합니다. 조건을 좁혀 주세요.</div>':'');
}
document.querySelectorAll('#s-search select,#s-search input').forEach(e=>e.addEventListener('input',run));run();

// 회사 상세
const corps=uniq(C.map(c=>c.corp_name+' ('+c.stock_code+')')).sort();
document.getElementById('s-corp').innerHTML='<div class="filters"><div style="grid-column:1/-1"><label>회사 선택</label><select id="corp"><option value="">회사를 선택하세요</option>'+
 corps.map(x=>'<option>'+esc(x)+'</option>').join('')+'</select></div></div><div id="corp-out"></div>';
document.getElementById('corp').addEventListener('input',e=>{
 const v=e.target.value;if(!v){document.getElementById('corp-out').innerHTML='';return}
 const rows=C.filter(c=>c.corp_name+' ('+c.stock_code+')'===v);
 const ys=uniq(rows.map(c=>c.fiscal_year)).sort().reverse();
 const g=(y,s)=>rows.find(c=>c.fiscal_year===y&&c.scope===s);
 let h='<h2>연도별 의견</h2><div class="tw"><table><thead><tr><th>사업연도</th><th>감사인</th><th>별도 내부회계</th><th>연결 내부회계</th><th>재무제표 감사의견</th><th>사업보고서 대조</th><th>원문</th></tr></thead><tbody>';
 ys.forEach(y=>{const s=g(y,'별도'),c=g(y,'연결');h+='<tr><td>'+y+'</td><td>'+esc(s&&s.auditor)+'</td><td>'+esc(s&&opLabel(s))+'</td><td>'+(c?esc(opLabel(c)):'해당 없음')+
  '</td><td>'+esc(s&&s.fs_opinion)+'</td><td>'+esc(s&&s.biz_compare)+'</td><td>'+(s?'<a href="'+esc(s.dart_url)+'" target="_blank" rel="noopener">DART</a>':'')+'</td></tr>'});
 h+='</tbody></table></div><h2>사례</h2>'+rows.map(card).join('');
 document.getElementById('corp-out').innerHTML=h});

// 검증
const un=C.filter(c=>c.opinion==='판정불가'), mm=C.filter(c=>c.biz_compare==='불일치'||c.biz_compare==='비교불가');
document.getElementById('s-check').innerHTML='<h2>금감원 발표 수치와 비교</h2><div class="note">별도 기준, 인증수준이 감사인 회사. 금감원 분석대상은 직전 사업연도말 자산 1천억원 이상 상장법인(코넥스 포함)입니다.</div>'+table(D.fss)+'<h2>판정불가 ('+un.length+'건)</h2><div class="note">판정 규칙(config/opinion_rules.yaml)에 맞는 문구가 없어 판정하지 못한 건입니다.</div>'+
 (un.length?un.map(c=>card(c)+'<div class="note">사유: '+esc(c.note)+'</div>').join(''):'<div class="note">없음</div>')+
 '<h2>감사보고서와 사업보고서 기재 대조 ('+mm.length+'건)</h2>'+
 (mm.length?'<div class="tw"><table><thead><tr><th>회사</th><th>사업연도</th><th>구분</th><th>감사보고서</th><th>사업보고서 기재</th><th>결과</th><th>내용</th></tr></thead><tbody>'+
 mm.map(c=>'<tr><td>'+esc(c.corp_name)+'</td><td>'+c.fiscal_year+'</td><td>'+esc(c.scope)+'</td><td>'+esc(c.auditor)+' '+esc(opLabel(c))+'</td><td>'+esc(c.biz_auditor)+' '+esc(c.biz_level)+' '+esc((c.biz_opinion||'').slice(0,80))+
 '</td><td>'+esc(c.biz_compare)+'</td><td>'+esc(c.biz_diff)+'</td></tr>').join('')+'</tbody></table></div>':'<div class="note">없음</div>');
show('s-sum');
</script></body></html>
"""
