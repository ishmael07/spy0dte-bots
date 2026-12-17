"use strict";
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const money = n => n==null ? "—" : n.toLocaleString("en-US",{style:"currency",currency:"USD"});
const percent = n => (n>0?"+":"")+n.toFixed(1)+"%";
const pnl = n => n==null ? "—" : '<span class="num '+(n<0?"neg":"pos")+'">'+(n>0?"+":"")+money(n)+'</span>';
const change = n => '<span class="num '+(n<0?"neg":"pos")+'">'+percent(n)+'</span>';
const date = d => new Date(d+"T12:00:00Z").toLocaleDateString("en-US",{month:"short",day:"numeric",timeZone:"UTC"});
const cells = (a,tag) => a.map(x=>'<'+tag+'>'+x+'</'+tag+'>').join("");
const table = (header, rows, pick=-1) => '<div class="scroll"><table><thead><tr>'+cells(header,"th")+'</tr></thead><tbody>'+
 rows.map((r,i)=>'<tr class="'+(i===pick?'pick':'')+'">'+cells(r,"td")+'</tr>').join("")+'</tbody></table></div>';
const stat = (k,v,s) => '<div><small>'+k+'</small><strong>'+v+'</strong><small>'+s+'</small></div>';
const tile = (k,v,s) => '<div><small>'+k+'</small><b>'+v+'</b><p>'+s+'</p></div>';
const line = (k,v) => '<div class="line"><small>'+k+'</small><span>'+v+'</span></div>';
const button = (k,v,t) => '<button class="link" data-'+k+'="'+esc(v)+'">'+esc(t)+'</button>';
let data, run, mode="daily", idx=0, selected="2026-11-05", activeBot="noise_plus", latest=null, feedOK=false;
const timed = {
 "2026-10-28":["14:00 · Fed decision","https://www.federalreserve.gov/newsevents/pressreleases/monetary20261028a.htm"],
 "2026-11-06":["08:30 · Jobs report","https://www.bls.gov/schedule/news_release/empsit.htm"],
 "2026-11-10":["08:30 · CPI","https://www.bls.gov/news.release/archives/cpi_11102026.htm"],
 "2026-11-13":["08:26 · Premarket brief","https://www.investopedia.com/5-things-to-know-stock-market-november-13-2026-12250347"],
 "2026-12-04":["08:30 · Jobs report","https://www.bls.gov/schedule/news_release/empsit.htm"],
 "2026-12-09":["14:00 · Fed decision","https://www.federalreserve.gov/newsevents/pressreleases/monetary20261209a.htm"],
 "2026-12-10":["08:30 · CPI","https://www.bls.gov/news.release/archives/cpi_12102026.htm"],
 "2026-12-14":["10:45 · Intraday report","https://www.fidelity.com/news/article/us-markets/202612141045RTRSNEWSCOMBINED_L6N47P0T6_1"]
};
function show(view) {
 if(!["forward","bots","study","replay"].includes(view)) view="replay";
 document.querySelectorAll("section").forEach(s=>s.hidden=s.id!==view);
 document.querySelectorAll(".views button").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.view===view)));
 if(data && view==="replay") chart();
}
function replay(){
 const mixed=$("source").value==="mixed";
 if(mode==="selective" && mixed) $("source").value="strict";
 $("source").disabled=mode==="selective";
 document.querySelectorAll("[data-mode]").forEach(b=>b.setAttribute("aria-pressed",String(mode===b.dataset.mode)));
 const restart=$("segment").value==="restart", slip=$("slip").value;
 run=data.runs[[$("source").value==="mixed"?"mixed":mode,slip,$("segment").value].join("-")];
 const r=run.stats, rows=run.rows, first=data.days[rows[0].day].open, spy=data.days[rows.at(-1).day].close/first;
 const index=6974.08/(restart?7550.84:7786.36);
 $("metrics").innerHTML='<div class="metrics">'+stat("Simulated balance",money(r.cash),change((r.cash/500-1)*100)+" from $500")+
 stat("Max drawdown",r.dd.toFixed(1)+"%","Session closes")+stat("Win rate",r.trades?(100*r.wins/r.trades).toFixed(1)+"%":"—",r.wins+" wins / "+r.trades+" entries")+'</div>';
 $("check").innerHTML='<b>Profit concentration</b> &nbsp; Removing the two best entries leaves '+pnl(r.less2)+' net on the remaining tickets. '+
  (r.missing?r.missing+' missing exit'+(r.missing===1?"":"s")+' charged at full loss. ':"")+'SPY returned '+percent(100*(spy-1))+' and the <a href="https://finance.yahoo.com/quote/%5EGSPC/history/">S&amp;P 500 price index</a> returned '+percent(100*(index-1))+'. '+
  (mixed && mode==="daily"?'Includes trade closes used as fill proxies. ':'Indicative quotes with unknown size. ')+
  (restart?'Fresh $500 start, same parameters.':'<button class="link" id="tryRestart">Test a Nov 12 restart →</button>');
 if($("tryRestart")) $("tryRestart").onclick=()=>{$("segment").value="restart";replay()};
 $("day").innerHTML=rows.map((s,i)=>'<option value="'+i+'">'+date(s.day)+' · '+(s.pnl==null?"Pass":money(s.pnl))+'</option>').join("");
 idx=rows.findIndex(s=>s.day===selected);
 if(idx<0) idx=0;
 inspect(idx);
}
function chart(){
 if(!run || $("replay").hidden)return;
 const rows=run.rows, first=data.days[rows[0].day].open;
 const ys=[500,...rows.map(r=>r.cash)], spy=[500,...rows.map(r=>500*data.days[r.day].close/first)];
 const w=Math.max(280,$("graph").clientWidth||680), h=w<470?218:248;
 const peak=Math.max(...ys,...spy), step=peak>1800?500:peak>850?400:200;
 const max=Math.ceil(peak/step)*step;
 const x=i=>44+(w-56)*i/rows.length, y=v=>h-26-(h-42)*v/max;
 const path=arr=>arr.map((v,i)=>(i?"L":"M")+x(i).toFixed(2)+","+y(v).toFixed(2)).join(" ");
 let z='<svg role="img" aria-label="Pulse and SPY account balances" viewBox="0 0 '+w+' '+h+'"><defs><linearGradient id="shade" x2="0" y2="1"><stop stop-color="#3866fc" stop-opacity=".18"/><stop offset="1" stop-color="#3866fc" stop-opacity=".01"/></linearGradient></defs>';
 for(let i=0;i<=max;i+=step)z+='<path d="M44 '+y(i)+'H'+w+'" stroke="#e7edf5"/><text x="37" y="'+(y(i)+4)+'" text-anchor="end" font-size="11" fill="#63778c">$'+i+'</text>';
 for(let i=0;i<rows.length;i+=Math.ceil(rows.length/(w<470?3:6)))z+='<text x="'+x(i+1)+'" y="'+(h-4)+'" text-anchor="middle" font-size="11" fill="#63778c">'+date(rows[i].day)+'</text>';
 z+='<path d="'+path(ys)+' L'+x(rows.length)+' '+y(0)+' L44 '+y(0)+'Z" fill="url(#shade)"/>'+
    '<path d="M44 '+y(500)+'H'+w+'" stroke="#929fb1" stroke-dasharray="3 4"/>';
 for(const [a,c,l] of [[spy,"#059a88",2],[ys,"#244bea",2.8]])z+='<path d="'+path(a)+'" stroke="'+c+'" stroke-width="'+l+'" stroke-linecap="round" stroke-linejoin="round" fill="none"/>';
 const sx=x(idx+1),sy=y(ys[idx+1]),tx=Math.max(44,Math.min(w-144,sx-70)),ty=sy<48?sy+14:sy-40;
 z+='<path d="M'+sx+' 9V'+y(0)+'" stroke="#8296ac" stroke-dasharray="3 3"/><circle cx="'+sx+'" cy="'+sy+'" r="5" stroke="white" stroke-width="2" fill="#244bea"/>'+
 '<rect x="'+tx+'" y="'+ty+'" width="143" height="27" rx="6" fill="#13243b"/><text x="'+(tx+71)+'" y="'+(ty+18)+'" text-anchor="middle" fill="white" font-size="12">'+date(rows[idx].day)+' · '+money(ys[idx+1])+'</text>';
 $("graph").innerHTML=z+'</svg>';
}
function inspect(i){
 idx=Math.min(run.rows.length-1,Math.max(0,i));
 const s=run.rows[idx], d=data.days[s.day], event=timed[s.day];
 selected=s.day;
 $("day").value=idx;$("prev").disabled=!idx;$("next").disabled=idx===run.rows.length-1;
 const trade=s.pnl!=null;
 $("review").innerHTML='<div class="flow">'+
 tile("Setup · "+(s.signal||"ET"),trade?(s.confirmed?"Trend continuation":"Return toward VWAP"):"No entry",s.spot?'SPY '+money(s.spot)+' · VWAP '+money(s.vwap)+' · '+Math.round(100*s.strength)+'% of range':esc(s.reason))+
 tile("Entry · "+(s.at||"—"),trade?"SPY "+s.symbol+" · "+money(s.entry):"Cash held",trade?'One contract · '+money(s.cost)+' debit'+(s.alert?' · Fed cap':''):"No qualifying fill")+
 tile((s.unresolved?"Reserved":"Exit")+" · "+(s.exit||"—"),pnl(s.pnl),trade?esc(s.why)+(s.unresolved?"":" · "+money(s.out)):"No debit")+'</div>'+
 '<p><b>'+date(s.day)+' market context</b> &nbsp;'+esc(d.note)+' <a href="'+esc(d.url)+'">AP recap ↗</a>'+(event?' · <a href="'+event[1]+'">'+event[0]+' ↗</a>':'')+'</p>'+
 '<p class="fine">Closing coverage is retrospective. '+d.minutes+' minutes had a valid two-sided quote somewhere on the chain. '+d.bars+' SPY bars. '+(s.coverage!=null?'Signal bar coverage '+(100*s.coverage).toFixed(0)+'%.':'')+'</p>'+
 '<details><summary>Decision timeline</summary>'+logs(s)+'</details>';
 $("others").textContent="Other bots on "+date(s.day)+" · "+d.other.length+" trades";
 $("comparisons").innerHTML='<p class="fine">$500 at 50% unless marked as an Apex or Edge ledger. Times follow the site’s recorded bar boundaries.</p>'+table(["Bot","Entry","Exit","Contract","Qty","Result","P&L"],d.other.map(t=>[esc(data.names[t.bot]||t.bot.replace("|500","")+" · ledger"),t.at,t.exit,esc(t.symbol),t.qty,esc(t.why),pnl(t.pnl)]));
 chart();ledger();
}
function logs(s){return (s.log||[]).map(([t,k,r])=>line(esc(t),'<b>'+esc(k)+'</b> · '+esc(r))).join("")||'<p>No decisions yet.</p>'}
function ledger(){
 const f=$("filter").value;
 const rows=run.rows.filter(s=>f==="all"||(f==="wins"&&s.pnl>0)||(f==="loss"&&s.pnl<0)||(f==="pass"&&s.pnl==null)).reverse();
 $("trades").innerHTML=rows.length?table(["Date","Contract","In","Out","Debit","Exit rule","P&L","Balance"],rows.map(s=>[
 button("session",s.day,date(s.day)),s.entry?s.symbol:"—",s.at||"—",s.exit||"—",money(s.cost),esc(s.why||"Pass"),pnl(s.pnl),money(s.cash)]),rows.findIndex(s=>s.day===selected)):'<p>No matching sessions.</p>';
}
function bots(){
 const key=[$("phase").value,$("cap").value,$("size").value].join("|")+$("rule").value;
 const names=Object.keys(data.names).sort((a,b)=>(data.matrix[b+"|"+key]?.[0]??-1)-(data.matrix[a+"|"+key]?.[0]??-1));
 $("leader").innerHTML=table(["Strategy","Balance","Return","Trades","Wins","Max drawdown"],names.map(k=>{
  const a=data.matrix[k+"|"+key];
  return [button("bot",k,data.names[k]),...(!a?Array(5).fill("—"):[money(a[0]),change(100*(a[0]/Number($("cap").value)-1)),a[1],a[2],a[3]+"%"])];
 }),names.indexOf(activeBot));
 const a=data.legacy[activeBot];
 $("diagnosis").innerHTML='<div class="eyebrow">REFERENCE · $500 · 50% · UNRESTRICTED</div><h2>'+esc(data.names[activeBot])+'</h2><p>'+esc(a.note)+'</p>'+
 '<div class="flow">'+tile("Best session",pnl(a.day[a.best].pnl),button("session",a.best,date(a.best)+" →"))+
 tile("Worst session",pnl(a.day[a.worst].pnl),button("session",a.worst,date(a.worst)+" →"))+
 tile("Paper P&L",pnl(a.paper),a.paperN+" completed orders")+'</div>'+
 '<p>On '+a.pairN+' matched round trips, buying one contract on a later ask and selling on a later bid gives '+pnl(a.pair)+' in total. This diagnostic excludes unpaired tickets, adds 2¢ and $0.65 per side and ignores resizing, adds and partial exits. It cannot reconstruct a portfolio.</p>'+groups(a.exits);
}
function groups(x){return table(["Exit","Trades","Winners","Net"],Object.entries(x).map(([k,v])=>[esc(k),v.n,v.w,pnl(v.pnl)]))}
function research(){
 const a=data.research;
 $("findings").innerHTML='<div class="flow">'+tile("Archived sessions",a.n,"Only 48 have the session coverage used here. Earlier rows summarize other trades.")+
 tile("Classic setups",a.survive+' / '+a.classic,"Positive at 5¢ in both earlier periods. These variants share data and signals.")+
 tile("Daily mean P&L",money((data.runs["daily-2-full"].stats.cash-500)/48), "95% block estimate "+money(data.band[0])+" to "+money(data.band[1])+". Includes zero.")+'</div>'+
 '<article><h2>Same idea, different markets</h2><p>Mean dollars per trade and sample counts from archived option prices. Breakouts include 2¢ plus $0.65 each way. Flow uses 2¢ per leg and an expiry payoff proxy. These are separate historical tests.</p>'+
 table(["Sample","First breakout","Cheap breakout","SPY flow","QQQ flow"],a.periods.map((x,i)=>[
 ["Feb ’24 – Jun ’25","Jul ’25 – Oct 8 ’26","Oct 9 – Dec 16 ’26"][i],...["breakout","cheap","flow","qqq"].map(k=>pnl(x[k][1])+" ("+x[k][0]+")")]))+
 '<p>Breakouts turned strongly positive only in the last window. Restricting the 9:33 straddle to less than 0.45% of SPY helped in both earlier periods. That test used one at-the-money contract and often exceeded Pulse’s budget. The QQQ cross-check has only two recent observations.</p>'+
 '<p>All five directional tests in the second period lost money at 2¢. The 2-point butterfly at 14:00 averaged $3.69, then lost $8.31 at 5¢. Only two of the 18 Edge filter proposals advanced to trials, both based on opening gaps.</p>'+
 '<details><summary>Inspect costs, structures and filters</summary>'+table(["Test · Jul ’25 to Oct 8 ’26","Mean per trade"],[...Object.entries(a.signals),...Object.entries(a.structures),...Object.entries(a.filters)].map(([k,v])=>[esc(k.replace("|test","").replaceAll("|"," · ")),pnl(v)]))+'</details></article>'+
 '<article><h2>How fragile was the result?</h2><p>Daily without the Fed cap finished at '+money(data.noFed)+'. Two Fed dates cannot validate that rule. The block estimate samples five-session stretches from the selected path. It ignores model selection and does not estimate future returns.</p><p>The full account carried earlier gains into November. A fresh $500 buys different strikes under the same budget rule. Both daily and selective lost money in that restart. See the <a href="https://github.com/ishmael07/spy0dte-bots/blob/main/pulse/README.md">technical audit</a> for the data gaps and execution assumptions.</p></article>';
 $("trials").innerHTML=table(["Entry","Wait","Loss brake","24 days · 2¢","48 days · 2¢","24 days · 5¢","48 days · 5¢"],data.trials.map(([k,h,b,...vals])=>[k==="range"?"daily":k,h+"m",b?"Yes":"No",...vals.map(money)]));
 const o=data.orders;
 $("reconcile").textContent=Object.keys(data.matrix).length+' archived configurations. Across both starting balances, '+o.missed+' of '+o.total+' order records were missed and '+o.closed+' had realized paper P&L. The remaining '+(o.total-o.missed-o.closed)+' have incomplete outcomes. The table shows simulations.';
 $("books").innerHTML=table(["Ledger","Cash","Attempts","Closed","Wins"],Object.entries(data.modes).map(([k,v])=>[esc(k.replace("|"," · $")),money(v.cash),v.attempts,v.closed,v.wins]));
 $("exits").innerHTML=groups(data.exits);
}
function forward(){
 const d=latest?.desk, a=d?.daily, news=d?.news, policy=d?.policy;
 const age=latest?.updated?(Date.now()-Date.parse(latest.updated))/60000:Infinity;
 const fresh=feedOK && latest?.active && age>=0 && age<6;
 const state=!feedOK?'Feed unavailable':!d?'Awaiting data':fresh?'Receiving':latest.active?'Stale':'Closed';
 document.querySelectorAll(".status").forEach(s=>{s.textContent=state;s.classList.toggle("fresh",fresh)});
 $("stamp").textContent=d?'Last snapshot '+new Date(latest.updated).toLocaleString("en-US",{timeZone:"America/New_York"})+' ET · '+latest.count+' settled sessions.':'The forward account starts at $500. No market observation is available yet.';
 $("preview").innerHTML='<h3>'+money(a?.cash??500)+'</h3><small>Paper cash · '+(d?esc(d.day)+' '+esc(d.time)+' ET':'Independent start')+'</small>'+
 line("Signal",esc(a?.stage||"Waiting for session"))+line("News",esc(!news?.available?"No fresh brief":news.reason?"Risk flagged":"No flag"))+
 line("Risk",policy?.scale===.5?"Half budget":"20% · $125 cap")+'<p class="fine">'+esc(a?.reason||"Pulse watches for a trend after 9:45 ET. Daily can trade toward VWAP from noon.")+'</p>';
 $("current").innerHTML='<div class="flow">'+tile("Daily · cash",money(a?.cash??500),esc(a?.stage||"Awaiting first observation"))+
 tile("Selective · cash",money(d?.selective?.cash??500),esc(d?.selective?.stage||"No noon fallback"))+
 tile("Latest SPY bar",money(d?.spot),d?esc(d.day)+" · "+esc(d.time)+" ET":"Market-hours observations")+'</div>'+
 '<article><h2>Market and news</h2><p>'+esc(news?.brief||"No same-day Edge briefing available.")+'</p><p>'+esc(news?.reason||"No current risk flag.")+
 ' Headline matches and the morning risk flag can halve the cap. The signal determines direction.</p>'+
 (news?.headlines||[]).map(h=>line(esc(h.time),esc(h.text)+(h.flag?" · flagged":""))).join("")+'</article>'+
 '<article><h2>Decision log</h2>'+["daily","selective"].map(k=>{
  const x=d?.[k];
  return '<h3>'+(k==="daily"?"Daily":"Selective")+'</h3><p>'+esc(x?.reason||"Waiting for fresh data")+
   (x?.budget!=null?' · Limit '+money(x.budget):'')+(x?.entry?' · '+esc(x.symbol)+' at '+money(x.entry):'')+
   (x?.stage==="Open"?' · Last bid '+money(x.mark):'')+(x?.pnl!=null?' · '+pnl(x.pnl):'')+'</p>'+
   (x?.atSignal?'<p>At signal · '+esc(x.atSignal.reason||"No flag")+' '+esc(x.atSignal.matched?.text)+'</p>':'')+
   (x?logs(x):'');
 }).join("")+'</article>';
 const n=latest?.next;
 $("learning").innerHTML='<p>The desk compares the standard and half budgets using identical starting balances each morning. It halves the next daily budget only when smaller trades beat standard in both halves of the last 20 paired sessions. It reverts if the advantage disappears.</p>'+
 '<div class="flow">'+tile("Evidence",(n?.n||0)+" / 20","Sessions with two resolved trades")+tile("Half minus standard",money(n?.early||0)+" / "+money(n?.late||0),"First ten / last ten so far")+tile("Next session",esc(n?.verdict||"Standard budget"),"Before headline reductions")+'</div>';
 $("forwardRows").innerHTML=latest?.history?.length?table(["Session","Daily","P&L","Selective","P&L"],latest.history.slice().reverse().map(r=>[esc(r.day),money(r.daily.cash),pnl(r.daily.pnl),money(r.selective.cash),pnl(r.selective.pnl)])):'<p>No settled paper sessions yet.</p>';
}
async function get(url){
 const r=await fetch(url,{cache:"no-store",signal:AbortSignal.timeout(12000)});
 if(!r.ok)throw Error('HTTP '+r.status);
 return r.json();
}
async function refresh(){
 if(document.hidden)return;
 const now=new Date().toLocaleTimeString("en-GB",{timeZone:"America/New_York",hour:"2-digit",minute:"2-digit"});
 const urls=["pulse-live.json"];
 if(now>="09:30"&&now<"16:00")urls.push("https://raw.githubusercontent.com/ishmael07/spy0dte-bots/live/live.json");
 const items=await Promise.allSettled(urls.map(get));
 feedOK=false;
 for(let i=0;i<items.length;i++){
  const x=i?items[i].value?.pulse:items[i].value;
  if(!x)continue;
  feedOK=true;
  if(!latest||Date.parse(x.updated)>Date.parse(latest.updated)||(!latest.updated&&x.updated))latest=x;
 }
 forward();
}
function openSession(day){
 if(!run.rows.some(r=>r.day===day)){$("segment").value="full";replay()}
 location.hash="replay";show("replay");
 inspect(run.rows.findIndex(r=>r.day===day));
 $("inspector").scrollIntoView({block:"start"});
}
document.addEventListener("click",e=>{
 const b=e.target.closest("button");
 if(!b)return;
 const q=b.dataset;
 if(q.view){location.hash=q.view;show(q.view)}
 if(!data)return;
 if(q.mode){mode=q.mode;replay()}
 if(q.session)openSession(q.session);
 if(q.bot){activeBot=q.bot;bots();$("diagnosis").scrollIntoView({block:"nearest"})}
});
window.addEventListener("hashchange",()=>show(location.hash.slice(1)));
window.addEventListener("resize",chart);
$("graph").onkeydown=e=>{if(run&&["ArrowLeft","ArrowRight"].includes(e.key)){e.preventDefault();inspect(idx+(e.key==="ArrowLeft"?-1:1))}};
$("graph").onclick=e=>{if(run){const r=$("graph").getBoundingClientRect();inspect(Math.round((e.clientX-r.left-44)/(r.width-56)*run.rows.length)-1)}};
$("day").onchange=()=>inspect(+$("day").value);
$("prev").onclick=()=>inspect(idx-1);$("next").onclick=()=>inspect(idx+1);
$("filter").onchange=ledger;
for(const k of ["source","segment","slip"])$(k).onchange=replay;
for(const k of ["cap","phase","size","rule"])$(k).onchange=bots;
async function boot(){
 forward();refresh();setInterval(refresh,90000);
 try{
  data=await get("pulse-data.json");
  replay();bots();research();show(location.hash.slice(1));$("message").hidden=true;
 }catch(e){
  $("message").hidden=false;$("message").textContent="The archive could not load. Refresh to try again.";
  console.error(e);
 }
}
boot();
