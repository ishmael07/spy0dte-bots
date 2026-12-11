"""Self-contained local HTML report (no CDN, no network). Built from the run folder's files only.
Keep it local: runs/ is git-ignored and nothing here is copied to docs/ (GitHub Pages)."""
import html
import json
import os

import pandas as pd

TRADE_COLS = ["arm", "horizon_min", "event_id", "session", "period", "window", "signal_ts", "direction", "spot",
              "abs_score", "status", "reason", "right", "strike", "option_id", "order_ts", "entry_obs_ts", "entry_bid",
              "entry_ask", "exit_due_ts", "exit_obs_ts", "exit_bid", "exit_ask", "exit_capped", "late_exit_ts",
              "late_exit_bid", "fees", "common"]


def _records(df):
    return json.loads(df.to_json(orient="records", date_format="iso"))


def build(run_dir):
    S = json.load(open(os.path.join(run_dir, "summary.json")))
    M = json.load(open(os.path.join(run_dir, "manifest.json")))
    T = pd.read_csv(os.path.join(run_dir, "trades.csv"), low_memory=False)
    cov = pd.read_csv(os.path.join(run_dir, "coverage.csv"))
    T = T[~T["arm"].str.startswith("placebo_r") | (T["arm"] == "placebo_r00")]
    net_cols = [c for c in T.columns if c.startswith("net_s")]
    payload = dict(summary=S, manifest=dict((k, M[k]) for k in ("run_id", "created_at_utc", "tier", "labels", "config_sha256",
                                                                   "data_sha256", "code", "rules_version", "config_path", "splits",
                                                                   "holdout_policy", "inputs")),
                   trades=_records(T[[c for c in TRADE_COLS if c in T.columns] + net_cols]),
                   coverage=_records(cov), net_cols=net_cols)
    fixture = S["tier"] == "synthetic fixture"
    doc = TEMPLATE.replace("__TITLE__", html.escape(f"Crowding Lab · {S.get('run_id', '')}")) \
                  .replace("__FIXTURE_CLASS__", "fixture" if fixture else "") \
                  .replace("__DATA__", json.dumps(payload, allow_nan=False, default=str).replace("</", "<\\/"))
    out = os.path.join(run_dir, "report.html")
    with open(out, "w") as f:
        f.write(doc)
    return out


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<style>
.viz-root{color-scheme:light;--surface-0:#f6f6f4;--surface-1:#ffffff;--border:#dddddd;--grid:#ececec;--text-primary:#191919;
 --text-secondary:#666666;--s1:#257de0;--s2:#f47230;--s3:#00b894;--good:#0aac23;--warning:#fbb315;--critical:#dc3c3d;
 --div-neg:#dc3c3d;--div-mid:#efefef;--div-pos:#257de0;}
@media (prefers-color-scheme: dark){.viz-root{color-scheme:dark;--surface-0:#111111;--surface-1:#191919;--border:#333333;--grid:#262626;
 --text-primary:#efefef;--text-secondary:#9c9c9c;--s1:#338ced;--s2:#e76624;--s3:#00a888;--div-mid:#383838;--div-neg:#eb6263;--div-pos:#338ced;}}
*{box-sizing:border-box}body{margin:0;font:14px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
.viz-root{background:var(--surface-0);color:var(--text-primary);min-height:100vh;padding:20px 24px 60px}
.fixture .viz-root{background-image:url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='520' height='260'><text x='10' y='150' transform='rotate(-18 260 130)' font-family='sans-serif' font-size='30' font-weight='700' fill='%23dc3c3d' fill-opacity='0.13'>SYNTHETIC FIXTURE · NOT MARKET DATA</text></svg>")}
.fixbanner{display:none}.fixture .fixbanner{display:block;position:sticky;top:0;z-index:20;background:#dc3c3d;color:#fff;font-weight:700;
 text-align:center;padding:8px;letter-spacing:.04em}
h1{font-size:22px;margin:4px 0 2px}h2{font-size:16px;margin:28px 0 8px}h3{font-size:14px;margin:16px 0 6px}
.muted{color:var(--text-secondary)}.small{font-size:12px}
.card{background:var(--surface-1);border:1px solid var(--border);border-radius:10px;padding:14px 16px;margin:10px 0}
.badges{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0}.badge{border:1px solid var(--border);border-radius:999px;padding:3px 10px;font-size:12px;font-weight:600;background:var(--surface-1)}
.badge.warn{border-color:var(--warning)}.badge.bad{border-color:var(--critical)}.badge.ok{border-color:var(--good)}
.verdict{font-size:17px;font-weight:700;margin:2px 0 8px}
table{border-collapse:collapse;width:100%;font-size:12.5px;font-variant-numeric:tabular-nums}
th,td{padding:5px 8px;border-bottom:1px solid var(--grid);text-align:right;white-space:nowrap}th{color:var(--text-secondary);font-weight:600;position:sticky;top:0;background:var(--surface-1)}
td:first-child,th:first-child{text-align:left}.l{text-align:left}
.scroll{overflow:auto;max-height:520px}.controls{display:flex;flex-wrap:wrap;gap:12px;align-items:center;margin:8px 0}
.controls label{font-size:12px;color:var(--text-secondary)}select,input{font:inherit;font-size:13px;padding:3px 6px;border:1px solid var(--border);border-radius:6px;background:var(--surface-1);color:var(--text-primary)}
.sw{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px;vertical-align:-1px}
.icon{font-weight:700;margin-right:4px}.pass{color:var(--good)}.fail{color:var(--critical)}
.grid2{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:12px}.grid2>div{min-width:0}@media(max-width:900px){.grid2{grid-template-columns:1fr}}
svg text{fill:var(--text-secondary);font-size:11px}.tip{position:fixed;pointer-events:none;background:var(--surface-1);border:1px solid var(--border);
 border-radius:8px;padding:6px 9px;font-size:12px;box-shadow:0 2px 10px rgba(0,0,0,.15);display:none;z-index:30;white-space:nowrap}
.hmcell{stroke:var(--surface-1);stroke-width:2}.neg{color:var(--critical)}.limits li{margin:3px 0}
</style></head>
<body class="__FIXTURE_CLASS__"><div class="fixbanner">SYNTHETIC FIXTURE — generated prices for a mechanics demo. Not market data. No conclusion about SPY is possible from this page.</div>
<div class="viz-root">
<h1>SPY 0DTE Crowding Lab</h1>
<div class="muted small" id="runline"></div>
<div class="badges" id="badges"></div>
<div class="card"><div class="verdict" id="verdict"></div><div id="gates"></div><div id="edge" class="small"></div></div>
<div class="card small limits"><b>Read this first.</b><ul id="limits"></ul></div>

<h2>Follow vs fade vs no-trade (matched crowd events) and original baselines</h2>
<div class="controls" id="ctl"></div>
<div class="card scroll"><table id="armtab"></table></div>
<div class="small muted">Expectancy is per filled trade in $ per 1 contract after the ask/bid spread, fees and the selected extra slippage.
Unresolved exits (no exit quote) stay in the denominator at a conservative bound (exit at $0). CI = 95% session-cluster bootstrap.
"common" = only events where follow <i>and</i> fade both got an entry fill. Placebo = random direction at a random minute in the same 30-minute slot of the same session.</div>
<h3>Base strategies alone vs the same strategies only when the crowd agrees</h3>
<div class="card scroll"><table id="basetab"></table></div>

<h2>Equity and drawdown by date</h2>
<div class="card"><div id="legend" class="small"></div><svg id="eq" width="100%" height="260"></svg><svg id="dd" width="100%" height="140"></svg></div>

<h2>Mornings (9:30–12:00 ET) vs afternoon vs full session</h2>
<div class="card"><table id="wintab"></table></div>

<h2>Strength by time of day</h2>
<div class="controls"><label>Heatmap <select id="hmmode"><option value="fwd">SPY forward return, all crowd readings (diagnostic, bps)</option>
<option value="follow">Follow trades, net $ per trade (crowd events)</option></select></label>
<label>Period <select id="hmper"><option>all</option><option>dev</option><option>holdout</option></select></label></div>
<div class="card"><svg id="hm" width="100%" height="230"></svg><div class="small muted" id="hmnote"></div></div>

<div class="grid2">
<div><h2>Paired comparisons (per-session differences)</h2><div class="card scroll"><table id="pairtab"></table></div>
<div class="small muted">Mean per-session difference in total net $ at headline cost, 95% session bootstrap. trend_only trades on its own
schedule (about 10 times per session), so "− trend_only" rows mostly reflect how often each arm trades, not per-trade quality.</div></div>
<div><h2>Cost sensitivity &amp; best-day removal</h2><div class="card scroll"><table id="senstab"></table></div>
<h2>SPY forward returns at events (diagnostic)</h2><div class="card"><table id="fwdtab"></table></div></div>
</div>
<div class="grid2">
<div><h2>Threshold sensitivity (development sessions only)</h2><div class="card"><table id="thrtab"></table>
<div class="small muted">Shown for transparency; the frozen threshold was not re-chosen from it.</div></div></div>
<div><h2>Walk-forward blocks (frozen config, nothing fitted)</h2><div class="card scroll"><table id="wftab"></table></div></div>
</div>
<h2>P&amp;L by market regime (ex-post day labels, descriptive only)</h2><div class="card scroll"><table id="regtab"></table></div>
<h2>Skips and missed exits</h2><div class="card scroll"><table id="skiptab"></table></div>
<h2>Data coverage</h2><div class="card small" id="covnote"></div><div class="card scroll"><table id="covtab"></table></div>

<h2>Trade inspector</h2>
<div class="controls" id="insctl"></div>
<div class="card scroll" style="max-height:640px"><table id="instab"></table></div>
<div class="small muted">Times are ET with raw UTC observation timestamps on hover. Entry = ask, exit = bid. Mid prices are not used for P&amp;L.</div>
<h2>Run manifest</h2><div class="card small" id="man"></div>
</div>
<div class="tip" id="tip"></div>
<script id="payload" type="application/json">__DATA__</script>
<script>
const P=JSON.parse(document.getElementById('payload').textContent),S=P.summary,M=P.manifest,TR=P.trades;
const $=id=>document.getElementById(id), esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const fm=(x,d=2)=>x==null||Number.isNaN(x)?'–':(+x).toFixed(d), fd=x=>x==null?'–':((x<0?'−$':'$')+Math.abs(x).toFixed(2));
const pct=x=>x==null?'–':(100*x).toFixed(0)+'%';
const etf=new Intl.DateTimeFormat('en-US',{timeZone:'America/New_York',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false});
const et=s=>s?etf.format(new Date(s)):'';
const COLORS={follow:'var(--s1)',fade:'var(--s2)',trend_only:'var(--s3)'};
const tip=$('tip');function showTip(e,h){tip.innerHTML=h;tip.style.display='block';tip.style.left=Math.min(e.clientX+14,innerWidth-tip.offsetWidth-8)+'px';tip.style.top=(e.clientY+14)+'px'}
function hideTip(){tip.style.display='none'}
// header
$('runline').textContent=`run ${S.run_id} · rules ${S.rules_version} · primary exit ${S.primary_horizon_min} min · fee $${S.fee_per_contract_side}/contract/side · created ${M.created_at_utc}`;
const nE=S.sessions.eligible.length,nF=S.sessions.found.length;
$('badges').innerHTML=S.labels.map(l=>`<span class="badge ${/SYNTHETIC|EXPLORATORY|NOT NBBO|APPROX/.test(l)?'warn':''}">${esc(l)}</span>`).join('')+
 `<span class="badge ${nE>=30?'ok':'bad'}">coverage: ${nE}/${nF} sessions usable · ${S.sessions.dev.length} dev + ${S.sessions.holdout.length} holdout</span>`;
$('verdict').textContent=S.gates.verdict;
$('gates').innerHTML='<table>'+S.gates.checks.map(c=>`<tr><td class="l"><span class="icon ${c.ok?'pass':'fail'}">${c.ok?'✓ pass':'✗ fail'}</span>${esc(c.name)}</td><td>need ${esc(c.need)}</td><td>have ${esc(c.have)}</td></tr>`).join('')+'</table>';
$('edge').innerHTML='Primary comparison (holdout, '+S.primary_horizon_min+'-min exit, $'+S.headline_slippage.toFixed(2)+' slippage + fees, vs no-trade): '+Object.entries(S.gates.edge).map(([a,v])=>`<b>${a}</b>: ${esc(v)}`).join(' · ');
$('limits').innerHTML=S.limits.concat(S.data_notes).map(x=>`<li>${esc(x)}</li>`).join('');
// controls
const ctl={scope:['holdout','dev','all'],window:['all','morning','afternoon'],sample:['full','common'],slippage:[...new Set(S.arm_table.map(r=>r.slippage))],horizon:[...new Set(S.arm_table.map(r=>r.horizon_min))].sort((a,b)=>a-b)};
const st={scope:'holdout',window:'all',sample:'full',slippage:S.headline_slippage,horizon:S.primary_horizon_min};
$('ctl').innerHTML=Object.entries(ctl).map(([k,v])=>`<label>${k} <select data-k="${k}">${v.map(x=>`<option ${x==st[k]?'selected':''}>${x}</option>`).join('')}</select></label>`).join('');
$('ctl').addEventListener('change',e=>{const k=e.target.dataset.k;st[k]=['slippage','horizon'].includes(k)?+e.target.value:e.target.value;render()});
const HEAD=['arm','events','filled','skipped','unresolved','exp / trade','95% CI','net / event','win %','avg win','avg loss','PF','max DD','total'];
function rowOf(r,label){const ci=r.ci?`[${fd(r.ci.lo)}, ${fd(r.ci.hi)}]`:'–';
 return `<tr><td class="l">${label??esc(r.arm)}</td><td>${r.events}</td><td>${r.filled}</td><td>${r.skipped}</td><td>${r.unresolved}</td><td class="${r.exp_per_trade<0?'neg':''}">${fd(r.exp_per_trade)}</td><td>${ci}</td><td>${fd(r.net_per_event)}</td><td>${pct(r.win_rate)}</td><td>${fd(r.avg_win)}</td><td>${fd(r.avg_loss)}</td><td>${fm(r.profit_factor)}</td><td>${fd(r.max_drawdown)}</td><td>${fd(r.total)}</td></tr>`}
function sel(arm,o={}){const q=Object.assign({},st,o);return S.arm_table.find(r=>r.arm===arm&&r.scope===q.scope&&r.window===q.window&&r.sample===q.sample&&r.slippage===q.slippage&&r.horizon_min===q.horizon)}
function render(){
 const arms=['no_trade','follow','fade','trend_only','placebo_pooled'];
 const sw=a=>COLORS[a]?`<span class="sw" style="background:${COLORS[a]}"></span>`:'';
 let h='<tr>'+HEAD.map(x=>`<th>${x}</th>`).join('')+'</tr>';
 for(const a of arms){const own=(a==='trend_only'||a==='placebo_pooled');if(own&&st.sample==='common')continue;
  const r=sel(a,(own||a==='no_trade')&&st.horizon!==S.primary_horizon_min?{horizon:S.primary_horizon_min}:{});
  if(r)h+=rowOf(r,sw(a)+a+(own?' <span class="muted small">('+(a==='trend_only'?'own fixed schedule':'random timing/direction')+(st.horizon!==S.primary_horizon_min?', primary horizon':'')+')</span>':''))}
 if(st.sample==='common')h+=`<tr><td class="l muted" colspan="14">trend_only and placebo trade their own times, so they have no matched "common" sample — switch to sample = full to see them.</td></tr>`;
 if(st.slippage!==S.headline_slippage)h+=`<tr><td class="l muted" colspan="14">95% CIs are computed at the headline cost ($${S.headline_slippage.toFixed(2)} slippage) only.</td></tr>`;
 const pl=S.placebo[st.scope];if(pl)h+=`<tr><td class="l muted" colspan="14">placebo spread across ${pl.reps} seeded reps (full sample, headline cost): mean ${fd(pl.mean)}, 5–95%: ${fd(pl.p05)} to ${fd(pl.p95)} per trade</td></tr>`;
 $('armtab').innerHTML=h;
 let b='<tr>'+HEAD.map(x=>`<th>${x}</th>`).join('')+'</tr>';
 for(const a of [...new Set(S.arm_table.map(r=>r.arm).filter(a=>a.startsWith('base')))].sort((x,y)=>x.replace('base+crowd','base').localeCompare(y.replace('base+crowd','base'))||x.length-y.length)){
  const r=sel(a,{horizon:S.primary_horizon_min});if(r)b+=rowOf(r,esc(a))}
 $('basetab').innerHTML=b;
 const w=['all','morning','afternoon'];let wt='<tr><th>arm</th>'+w.map(x=>`<th>${x}: trades</th><th>${x}: exp / trade</th><th>${x}: total</th>`).join('')+'</tr>';
 for(const a of ['follow','fade','trend_only']){wt+=`<tr><td class="l">${sw(a)}${a}</td>`+w.map(x=>{const r=sel(a,{window:x,horizon:a==='trend_only'?S.primary_horizon_min:st.horizon});return r?`<td>${r.filled}</td><td>${fd(r.exp_per_trade)}</td><td>${fd(r.total)}</td>`:'<td>–</td><td>–</td><td>–</td>'}).join('')+'</tr>'}
 $('wintab').innerHTML=wt;drawEquity();}
// equity
function drawEquity(){
 const col='net_s'+Math.round(st.slippage*100),sess=st.scope==='all'?S.sessions.eligible:S.sessions[st.scope];
 const series={};for(const a of ['follow','fade','trend_only']){const hz=a==='trend_only'?S.primary_horizon_min:st.horizon;
  const by={};for(const t of TR){if(t.arm!==a||t.horizon_min!==hz||!(t.status==='closed'||t.status==='unresolved'))continue;
   if(st.window!=='all'&&t.window!==st.window)continue;if(st.sample==='common'&&!t.common)continue;by[t.session]=(by[t.session]||0)+t[col]}
  let c=0,pk=0;series[a]=sess.map(d=>{c+=by[d]||0;pk=Math.max(pk,c);return {d,v:c,dd:c-pk,day:by[d]||0}})}
 $('legend').innerHTML=Object.keys(series).map(a=>`<span style="margin-right:14px"><span class="sw" style="background:${COLORS[a]}"></span>${a}</span>`).join('')+
  `<span class="muted">cumulative net $ (1 contract per trade), ${st.scope} sessions, window ${st.window}, ${st.sample} sample, slippage $${st.slippage.toFixed(2)}</span>`;
 line($('eq'),series,'v',sess,'cumulative net $');line($('dd'),series,'dd',sess,'drawdown $');}
function line(svg,series,key,sess,ylab){
 const W=svg.clientWidth||900,H=+svg.getAttribute('height'),m={l:62,r:14,t:10,b:24},iw=W-m.l-m.r,ih=H-m.t-m.b;
 const all=Object.values(series).flat().map(p=>p[key]);let lo=Math.min(0,...all),hi=Math.max(0,...all);if(lo===hi){hi+=1}
 const raw=(hi-lo)/4,mag=10**Math.floor(Math.log10(raw)),stp=[1,2,2.5,5,10].map(k=>k*mag).find(k=>k>=raw);lo=Math.floor(lo/stp)*stp;hi=Math.ceil(hi/stp)*stp;const nt=Math.round((hi-lo)/stp);
 const x=i=>m.l+(sess.length<2?iw/2:i*iw/(sess.length-1)),y=v=>m.t+ih-(v-lo)/(hi-lo)*ih;
 let s='';for(let k=0;k<=nt;k++){const v=lo+stp*k;s+=`<line x1="${m.l}" x2="${W-m.r}" y1="${y(v)}" y2="${y(v)}" stroke="var(--grid)"/><text x="${m.l-6}" y="${y(v)+4}" text-anchor="end">${v.toFixed(0)}</text>`}
 s+=`<line x1="${m.l}" x2="${W-m.r}" y1="${y(0)}" y2="${y(0)}" stroke="var(--text-secondary)" stroke-width="1"/>`;
 const step=Math.max(1,Math.ceil(sess.length/8));sess.forEach((d,i)=>{if(i%step===0)s+=`<text x="${x(i)}" y="${H-6}" text-anchor="middle">${d.slice(5)}</text>`});
 s+=`<text x="12" y="${m.t+ih/2}" transform="rotate(-90 12 ${m.t+ih/2})" text-anchor="middle">${ylab}</text>`;
 for(const [a,pts] of Object.entries(series)){s+=`<polyline fill="none" stroke="${COLORS[a]}" stroke-width="2" stroke-linejoin="round" points="${pts.map((p,i)=>x(i)+','+y(p[key])).join(' ')}"/>`}
 s+=`<line id="${svg.id}x" y1="${m.t}" y2="${m.t+ih}" stroke="var(--text-secondary)" stroke-dasharray="3 3" visibility="hidden"/><rect x="${m.l}" y="${m.t}" width="${iw}" height="${ih}" fill="transparent"/>`;
 svg.innerHTML=s;const cross=svg.querySelector('#'+svg.id+'x'),rect=svg.querySelector('rect');
 rect.onmousemove=e=>{const bx=svg.getBoundingClientRect(),i=Math.max(0,Math.min(sess.length-1,Math.round((e.clientX-bx.left-m.l)/(iw/Math.max(1,sess.length-1)))));
  cross.setAttribute('x1',x(i));cross.setAttribute('x2',x(i));cross.setAttribute('visibility','visible');
  showTip(e,`<b>${sess[i]}</b><br>`+Object.entries(series).map(([a,p])=>`<span class="sw" style="background:${COLORS[a]}"></span>${a}: ${fd(p[i][key])} (day ${fd(p[i].day)})`).join('<br>'))};
 rect.onmouseleave=()=>{cross.setAttribute('visibility','hidden');hideTip()}}
// heatmap
function drawHM(){const mode=$('hmmode').value,per=$('hmper').value,svg=$('hm');
 let rows=mode==='fwd'?S.heatmap_fwd:S.heatmap_follow.filter(r=>per==='all'||r.period===per);
 if(mode==='follow'&&per==='all'){const agg={};for(const r of S.heatmap_follow){const k=r.sb+'|'+r.tb;agg[k]=agg[k]||{sb:r.sb,tb:r.tb,s:0,count:0};agg[k].s+=r.mean*r.count;agg[k].count+=r.count}rows=Object.values(agg).map(r=>({sb:r.sb,tb:r.tb,mean:r.s/r.count,count:r.count}))}
 $('hmnote').textContent=mode==='fwd'?'Mean SPY return over the next '+S.primary_horizon_min+' min in the crowd\'s direction, every non-abstaining minute of eligible sessions (all periods; options not involved). Cells with fewer than 5 readings are faded.':
  'Mean net $ per follow trade (primary exit, headline cost). Cells with fewer than 5 trades are faded.';
 const tbs=[...new Set(rows.map(r=>r.tb))].sort(),sbs=[...new Set(rows.map(r=>r.sb))].sort().reverse();
 const W=svg.clientWidth||900,m={l:110,t:8,b:22,r:10},cw=(W-m.l-m.r)/Math.max(1,tbs.length),ch=Math.min(36,(230-m.t-m.b)/Math.max(1,sbs.length));
 const mx=Math.max(1e-9,...rows.filter(r=>r.count>=5).map(r=>Math.abs(r.mean||0)));
 const color=v=>{const t=Math.max(-1,Math.min(1,v/mx));return `color-mix(in oklab, var(${t<0?'--div-neg':'--div-pos'}) ${Math.round(Math.abs(t)*100)}%, var(--div-mid))`};
 let s='';sbs.forEach((b,j)=>{s+=`<text x="${m.l-6}" y="${m.t+j*ch+ch/2+4}" text-anchor="end">|score| ${b}</text>`});
 tbs.forEach((t,i)=>{s+=`<text x="${m.l+i*cw+cw/2}" y="${m.t+sbs.length*ch+14}" text-anchor="middle">${t}</text>`});
 for(const r of rows){const i=tbs.indexOf(r.tb),j=sbs.indexOf(r.sb);
  s+=`<rect class="hmcell" x="${m.l+i*cw}" y="${m.t+j*ch}" width="${cw}" height="${ch}" rx="3" fill="${color(r.mean||0)}" fill-opacity="${r.count>=5?1:.35}" data-t="${esc(`${r.tb} ET · |score| ${r.sb}<br>${mode==='fwd'?fm(r.mean,2)+' bps':fd(r.mean)+' / trade'} · n=${r.count}`)}"/>`}
 svg.setAttribute('height',m.t+sbs.length*ch+m.b+4);svg.innerHTML=s;
 svg.querySelectorAll('rect').forEach(el=>{el.onmousemove=e=>showTip(e,el.dataset.t);el.onmouseleave=hideTip})}
$('hmmode').onchange=drawHM;$('hmper').onchange=drawHM;
// static tables
const tab=(id,cols,rows,fmt={})=>{$(id).innerHTML='<tr>'+cols.map(c=>`<th>${c}</th>`).join('')+'</tr>'+rows.map(r=>'<tr>'+cols.map((c,i)=>`<td class="${i===0||(typeof r[c]==='string'&&!fmt[c])||Array.isArray(r[c])?'l':''}">${fmt[c]?fmt[c](r[c],r):esc(r[c]??'–')}</td>`).join('')+'</tr>').join('')};
tab('pairtab',['scope','comparison','mean','lo','hi','n_sessions'],S.paired.filter(r=>r.n_sessions),{mean:fd,lo:fd,hi:fd});
const sens=Object.entries(S.sensitivity).map(([k,v])=>Object.assign({key:k},Object.fromEntries(Object.entries(v.cost).map(([c,x])=>['slip '+c,x])),{'ex-best-day':v.exclude_best_day?v.exclude_best_day.exp_per_trade:null,'best day':v.exclude_best_day?v.exclude_best_day.best_day:null}));
tab('senstab',sens.length?Object.keys(sens[0]):[],sens,Object.fromEntries(Object.keys(sens[0]||{}).filter(k=>k.startsWith('slip')||k==='ex-best-day').map(k=>[k,fd])));
tab('fwdtab',['scope','horizon_min','n','mean_bps','hit_rate'],S.forward_returns,{mean_bps:x=>fm(x,2),hit_rate:pct});
const th=S.threshold_sensitivity_dev_only||[];tab('thrtab',th.length?Object.keys(th[0]):[],th,{follow_exp_per_trade:fd,fade_exp_per_trade:fd});
tab('wftab',['fold','test_from','test_to','n_test','follow_filled','follow_exp','follow_total','fade_filled','fade_exp','fade_total'],S.walkforward,{follow_exp:fd,follow_total:fd,fade_exp:fd,fade_total:fd});
tab('regtab',['arm','regime','period','trades','total','exp_per_trade'],S.regimes,{total:fd,exp_per_trade:fd});
tab('skiptab',['arm','horizon_min','status','reason','n'],S.skip_reasons);
const ex=S.sessions.excluded.map(e=>`${e.session}: ${e.reason}`);
$('covnote').innerHTML=`Requested span ${S.sessions.requested_span?S.sessions.requested_span.join(' → '):'–'} · ${nF} session files · ${nE} usable · holdout ${S.sessions.holdout[0]||'–'} → ${S.sessions.holdout.slice(-1)[0]||'–'}<br>Excluded: ${ex.length?esc(ex.join(' · ')):'none'}`;
const cc=['session','calendar','usable','reason','bars','expected_bars','bar_coverage','quotes_raw','quotes_ok','quote_coverage','longest_quote_gap_min','first_ok_quote_et','last_ok_quote_et','hard_exit_et','cov_09h','cov_10h','cov_11h','cov_12h','cov_13h','cov_14h','cov_15h'];
const exc=[...new Set(P.coverage.flatMap(r=>Object.keys(r).filter(k=>k.startsWith('excl_'))))];
tab('covtab',cc.concat(exc),P.coverage,Object.fromEntries(['bar_coverage','quote_coverage','cov_09h','cov_10h','cov_11h','cov_12h','cov_13h','cov_14h','cov_15h'].map(k=>[k,pct])));
// inspector
const ia=[...new Set(TR.map(t=>t.arm))].sort(),is={arm:'follow',status:'any',session:'any',horizon:String(S.primary_horizon_min)};
const opts={arm:ia,status:['any','closed','unresolved','skipped'],session:['any',...new Set(TR.map(t=>t.session))].sort(),horizon:[...new Set(TR.map(t=>String(t.horizon_min)))]};
$('insctl').innerHTML=Object.entries(opts).map(([k,v])=>`<label>${k} <select data-k="${k}">${[...new Set(v)].map(x=>`<option ${x==is[k]?'selected':''}>${x}</option>`).join('')}</select></label>`).join('');
$('insctl').addEventListener('change',e=>{is[e.target.dataset.k]=e.target.value;insp()});
function insp(){const col='net_s'+Math.round(S.headline_slippage*100);
 const rows=TR.filter(t=>t.arm===is.arm&&String(t.horizon_min)===is.horizon&&(is.status==='any'||t.status===is.status)&&(is.session==='any'||t.session===is.session)).slice(0,1500);
 const tt=(s)=>s?`<span title="${esc(s)} (UTC)">${et(s)}</span>`:'–';
 $('instab').innerHTML='<tr>'+['session','period','signal (ET)','dir','spot','|score|','contract','order eligible','entry quote seen','entry bid/ask','exit due','exit quote seen','exit bid/ask','status','reason','net $ (headline)','common'].map(x=>`<th>${x}</th>`).join('')+'</tr>'+
 rows.map(t=>`<tr><td class="l">${t.session}</td><td>${t.period}</td><td>${tt(t.signal_ts)}</td><td>${t.direction>0?'up':t.direction<0?'down':'–'}</td><td>${fm(t.spot)}</td><td>${fm(t.abs_score,3)}</td><td>${t.right?t.right+fm(t.strike,0):'–'}</td><td>${tt(t.order_ts)}</td><td>${tt(t.entry_obs_ts)}</td><td>${t.entry_ask!=null?fm(t.entry_bid)+' / '+fm(t.entry_ask):'–'}</td><td>${tt(t.exit_due_ts)}${t.exit_capped?' (capped)':''}</td><td>${tt(t.exit_obs_ts)}${t.late_exit_ts?' late mark '+tt(t.late_exit_ts):''}</td><td>${t.exit_bid!=null?fm(t.exit_bid)+' / '+fm(t.exit_ask):'–'}</td><td class="l">${t.status}</td><td class="l">${esc(t.reason)}</td><td class="${t[col]<0?'neg':''}">${fd(t[col])}</td><td>${t.common?'✓':''}</td></tr>`).join('')}
// manifest
$('man').innerHTML=`config <code>${esc(M.config_path)}</code> sha256 <code>${M.config_sha256.slice(0,16)}…</code> · data sha256 <code>${M.data_sha256.slice(0,16)}…</code> · code <code>${esc((M.code.commit||'').slice(0,10))}</code>${M.code.crowding_code_dirty?' (uncommitted crowding code)':''}<br>${esc(M.holdout_policy)}<br>inputs: ${M.inputs.length} files`;
render();drawHM();insp();addEventListener('resize',()=>{drawEquity();drawHM()});
</script></body></html>
"""
