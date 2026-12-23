<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Quant AI · Терминал</title>
<style>
:root{color-scheme:dark;--bg:#090e17;--p:#101825;--line:#233043;--mut:#93a4bc;--a:#56e2c4;--red:#ff7788;--gold:#f5bf64;--blue:#91afff}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:#ecf2fa;font:14px/1.5 Inter,Arial,sans-serif;font-variant-numeric:tabular-nums}button,input,select{font:inherit;color:inherit;background:#172232;border:1px solid var(--line);border-radius:8px;padding:9px 12px;cursor:pointer;max-width:100%}button:hover,button.on{color:var(--a);background:#173438}button:focus-visible{outline:2px solid var(--a)}svg{vertical-align:middle}aside{width:218px;position:fixed;inset:0 auto 0 0;border-right:1px solid var(--line);background:#0c131f;padding:22px 13px;display:flex;flex-direction:column;overflow:auto;z-index:5}.brand{display:flex;align-items:center;gap:11px;font-size:21px;font-weight:750;letter-spacing:-.6px;padding:0 9px 14px}.brand span{color:var(--a)}nav button{width:100%;text-align:left;border:0;background:none;color:#aab9ce;display:flex;align-items:center;gap:12px;margin:2px 0;padding:10px 12px}nav small{display:block;margin:20px 12px 7px;text-transform:uppercase;font-size:10px;letter-spacing:1.6px;color:#7689a3;font-weight:700}.foot{margin-top:auto;color:var(--mut);font-size:12px;padding:20px 10px 0}.dot{display:inline-block;width:7px;height:7px;border-radius:100%;background:currentColor;margin-right:6px}main{margin-left:218px;padding:0 27px 34px;max-width:1740px}header,.row,.between,.tabs,.pair{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.between,header{justify-content:space-between}header{min-height:76px;border-bottom:1px solid var(--line);margin-bottom:22px}h1,h2,h3,p{margin:0}h1{font-size:23px;letter-spacing:-.6px}h2{font-size:17px;letter-spacing:-.25px}h3{font-size:14px}p,.mut,small{color:var(--mut)}p{margin:9px 0}small{font-size:12px}.pill{font-size:11px;font-weight:700;letter-spacing:.35px;padding:5px 9px;border-radius:6px;color:var(--gold);background:#342c20;display:inline-block}.up{color:var(--a)}.down{color:var(--red)}.blue{color:var(--blue)}.gold{color:var(--gold)}.pill.up{background:#133733}.pill.down{background:#3a202d}.grid,.two,.split{display:grid;gap:16px;grid-template-columns:repeat(4,minmax(0,1fr));margin:16px 0}.two{grid-template-columns:repeat(2,minmax(0,1fr))}.split{grid-template-columns:minmax(0,1.9fr) minmax(300px,1fr)}section,.tile{background:var(--p);border:1px solid var(--line);border-radius:14px;padding:18px;min-width:0}section+section{margin-top:16px}.two section,.split section{margin:0}.tile{text-align:left;position:relative;overflow:hidden;padding:15px 16px}.tile strong{display:block;font-size:clamp(18px,1.6vw,26px);margin:10px 0 3px;letter-spacing:-.5px}.tile.active{border-color:#327e78}.spark{position:absolute;right:10px;bottom:12px;width:37%;height:40px}.coin{display:inline-grid;place-items:center;border-radius:50%;height:29px;width:29px;font-weight:bold;font-size:17px;flex-shrink:0}.pair{gap:8px;flex-wrap:nowrap;font-weight:bold}.pair small{font-weight:400}.tabs{gap:3px}.tabs button,.link{border:0;background:transparent;color:var(--mut);font-size:13px;padding:6px 10px}.link{color:var(--a);padding:4px}canvas{width:100%;height:300px;display:block;touch-action:pan-y}#ohlc{font:12px/1.6 monospace;color:var(--mut);min-height:20px;margin:10px 0 3px}.scroll{overflow:auto;max-width:100%}table{width:100%;border-collapse:collapse;text-align:right;white-space:nowrap}td,th{padding:13px 9px;border-bottom:1px solid #202d40}tr:last-child td{border:none}td:first-child,th:first-child{text-align:left;padding-left:0}td:last-child,th:last-child{padding-right:0}th{font-size:12px;color:var(--mut);font-weight:500}tr[data-s]{cursor:pointer}tr[data-s]:hover{background:#162435}.track{height:5px;background:#293449;border-radius:4px;overflow:hidden;margin:8px 0}.track i{display:block;background:var(--a);height:100%}.line{display:flex;justify-content:space-between;gap:15px;padding:11px 0;border-bottom:1px solid var(--line)}.line:last-child{border:none}.notice{border:1px solid #554429;background:#251f19;color:#ebc78d;padding:12px 16px;border-radius:10px;margin:14px 0}.note{margin:17px 0;color:var(--mut);font-size:12px}.menu{display:none}.controls{margin-bottom:16px}.controls input{max-width:220px}label{color:var(--mut);display:flex;flex-direction:column;gap:6px}input{min-width:0;width:100%;cursor:text}form{display:grid;grid-template-columns:1fr 1fr;gap:12px}.primary{background:var(--a);color:#072720;font-weight:700}footer{font-size:12px;color:var(--mut);padding:18px 0}.mono{font-family:monospace}.compact td{padding-top:12px;padding-bottom:12px}.hist{max-height:490px;overflow:auto}.hist thead{position:sticky;top:0;background:var(--p)}.big{font-size:24px;font-weight:700}.hide{display:none}
@media(max-width:1200px){main{padding:0 16px 25px;margin-left:190px}aside{width:190px;padding:18px 7px}.grid,.two,.split{gap:10px}.spark{width:29%;height:26px}.tile{padding:13px}.split{grid-template-columns:minmax(0,1.55fr) minmax(285px,1fr)}section{padding:14px}}
@media(max-width:1030px){aside{display:none;width:222px;box-shadow:20px 0 50px #0009}aside.open{display:flex}.menu{display:block}main{margin:0}.split{grid-template-columns:1fr}.grid{grid-template-columns:1fr 1fr}.spark{width:38%}header{padding:14px 0;min-height:60px;margin-bottom:14px}}
@media(max-width:640px){main{padding:0 10px 18px}h1{font-size:20px}.two{grid-template-columns:1fr}.grid{gap:8px}.tile{padding:11px}.tile strong{font-size:18px}.spark{width:28%;height:21px;bottom:11px}.pair{font-size:13px;gap:5px}.coin{height:24px;width:24px;font-size:14px}canvas{height:252px}section{padding:13px}.tabs button{padding:6px 8px}header small{font-size:11px}.tile .mut{font-size:11px}td{font-size:13px}.grid .tile small{font-size:11px}.controls input{max-width:100%}form{grid-template-columns:1fr}#ohlc{font-size:11px}}
.tabs button.on{background:#193935;color:var(--a)}.wrap td:last-child{white-space:normal;min-width:160px}.wrap td{text-align:left}.wrap th{text-align:left}.wrap table{table-layout:auto}.wrap td:last-child{max-width:320px}</style>
<aside id="side"><div class="brand"><svg width="33" height="33" viewBox="0 0 36 36"><rect width="36" height="36" rx="10" fill="#56e2c4"/><path d="M7 23L14 15L19 20L28 10M21 10H28V17M8 28H28" stroke="#09242b" stroke-width="3" stroke-linejoin="round" fill="none"/></svg><div>Quant <span>AI</span></div></div><nav id="nav"></nav><div class="foot"><span class="gold">◈ Реальные ордера выкл.</span><br>Binance USDⓈ-M · v0.85.0</div></aside>
<main><header><div class="row"><button class="menu" aria-label="Меню" onclick="$('side').classList.toggle('open')">☰</button><h1 id="title"></h1></div><div class="row"><span class="pill" id="mode"></span><small id="stamp"></small><button id="refresh" onclick="refreshData()">Обновить</button></div></header><div id="alert"></div><div id="view"></div><footer>Binance Quant AI · Исследовательский режим. Реальные ордера не отправляются.</footer></main>
<script>
const D=BUNDLE_JSON;
const $=id=>document.getElementById(id), online=location.protocol.startsWith('http'), view=$('view');
const names=['Обзор','Сканер рынка','AI-прогнозы','Теханализ','Сигналы','Портфель','Риск-менеджмент','Бэктест','Обучение AI','История сделок','Мониторинг','Настройки','Paper Trading','Testnet'];
const icons=['M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z','M3 12a9 9 0 1 0 9-9M12 12l8-8M12 7a5 5 0 1 0 5 5','M12 2l3 7 7 3-7 3-3 7-3-7-7-3 7-3z','M6 2v4m0 10v6M3 6h6v10H3zM17 2v7m0 10v3M14 9h6v10h-6z','M2 13h5l3-9 4 16 3-7h5','M3 6h17v14H3zM3 6l14-3v3M21 11h-6v5h6z','M12 2l8 4v6q0 6-8 10-8-4-8-10V6zM8 12l3 3 5-6','M3 3v18h18M6 16l5-6 4 3 6-9','M4 4h16v16H4zM9 9h6v6H9zM8 1v3m8-3v3M8 20v3m8-3v3M1 8h3m-3 8h3m16-8h3m-3 8h3','M3 12a9 9 0 1 0 3-7L3 8m0-5v5h5M12 7v5l4 3','M2 4h20v13H2zM8 21h8m-4-4v4M5 11h3l2-4 4 7 2-3h3','M4 6h16M4 12h16M4 18h16M8 3v6m8 0v6m-7 0v6'];
icons.push(icons[5],icons[6]);
const icon=i=>'<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="'+icons[i]+'"/></svg>';
$('nav').innerHTML=names.map((n,i)=>({0:'<small>Аналитика</small>',5:'<small>Симуляция</small>',10:'<small>Система</small>',12:'<small>Виртуальный счёт</small>'}[i]||'')+'<button onclick="go('+i+')">'+icon(i)+n+'</button>').join('');
let page=0,sym='BTCUSDT',iv='4h',h='4',group='fresh',strategy='ensemble',count=64,ema=true,query='',live=null,busy=false,error='',selectedHistory='Все',sortBy='score',prefs={zone:'UTC',auto:false};
try{Object.assign(prefs,JSON.parse(localStorage.quant12||'{}'))}catch{}
const horizons={'4':'4 часа','24':'24 часа','168':'7 дней','720':'30 дней'},labels={ensemble:'Ансамбль',equal:'Равные веса',momentum:'Импульс',cash:'Без сделок'}, trend={up:'Рост',down:'Снижение',mixed:'Смешанный'};
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=(v,d=2)=>v==null?'—':Number(v).toLocaleString('ru-RU',{minimumFractionDigits:d,maximumFractionDigits:d}), pct=(v,d=2)=>v==null?'—':fmt(v*100,d)+'%',pr=v=>fmt(v,v<10?4:2),color=x=>x>=0?'up':'down',date=(ms,short=false)=>new Intl.DateTimeFormat('ru-RU',{timeZone:prefs.zone,day:'2-digit',month:'2-digit',...short?{}:{year:'numeric',hour:'2-digit',minute:'2-digit'}}).format(ms);
const pill=s=>'<span class="pill '+(s==='LONG'?'up':s==='SHORT'?'down':'')+'">'+esc(s)+'</span>',line=(a,b)=>'<div class="line"><span class="mut">'+a+'</span><span>'+b+'</span></div>',card=(a,b,c='')=>'<div class="tile"><span class="mut">'+a+'</span><strong>'+b+'</strong><small>'+c+'</small></div>',grid=a=>'<div class="grid">'+a.join('')+'</div>',panel=(a,b)=>'<section><h2>'+a+'</h2>'+b+'</section>',table=(a,b)=>'<div class="scroll"><table><thead><tr>'+a.map(x=>'<th>'+x+'</th>').join('')+'</tr></thead><tbody>'+b.join('')+'</tbody></table></div>',tr=(a,x='')=>'<tr '+x+'>'+a.map(v=>'<td>'+v+'</td>').join('')+'</tr>';
const symbols=Object.keys(D.bars), coin=s=>'<div class="pair"><span class="coin" style="background:'+({BTC:'#f69722',ETH:'#647bea',SOL:'#7854c8',XRP:'#345576',ZEC:'#b88023',HYPE:'#127d77'}[s.slice(0,-4)]||'#415777')+'">'+({BTC:'₿',ETH:'♦',SOL:'≋',XRP:'✕',ZEC:'Z',HYPE:'H'}[s.slice(0,-4)]||'•')+'</span>'+esc(s.slice(0,-4))+'<small>/USDT</small></div>';
const select=(opts,v,fn)=>'<select aria-label="Выбор" onchange="'+fn+'">'+Object.entries(opts).map(([k,n])=>'<option value="'+esc(k)+'" '+(String(v)===k?'selected':'')+'>'+esc(n)+'</option>').join('')+'</select>';
const tabs=(opts,v,fn)=>'<div class="tabs">'+Object.entries(opts).map(([k,n])=>'<button class="'+(String(v)===k?'on':'')+'" onclick="'+fn+"('"+k+"')"+'">'+n+'</button>').join('')+'</div>';
const symSel=()=>select(Object.fromEntries(symbols.map(s=>[s,s])),sym,'choose(this.value)'),period=()=>tabs(horizons,h,'horizon');
function choose(s){sym=s;render()}
function horizon(k){h=k;render()}
function interval(k){iv=k;render()}
function go(i){if(i===2)localMode=false;page=i;if(i===8)readLearning();if(i===10)refreshData();if(i===12)paperUpdate();if(i===13)demoCall("status");$('side').classList.remove('open');window.scrollTo(0,0);render()}
function spark(a){
 let lo=Math.min(...a),hi=Math.max(...a),c=a.at(-1)>=a[0]?'#56e2c4':'#ff7788',pts=a.map((v,i)=>i*100/(a.length-1)+','+(35-31*(v-lo)/(hi-lo||1))).join(' ');
 return '<svg class="spark" viewBox="0 0 100 40" preserveAspectRatio="none"><polygon points="0,39 '+pts+' 100,39" fill="'+c+'" opacity=".09"/><polyline points="'+pts+'" fill="none" stroke="'+c+'" stroke-width="2"/></svg>'
}
function prices(){return grid(['BTCUSDT','ETHUSDT','SOLUSDT','XRPUSDT'].map(s=>{
 let a=D.bars[s]['1h'].slice(-25).map(b=>b[4]),r=a.at(-1)/a[0]-1;
 return '<button class="tile '+(sym===s?'active':'')+'" onclick="choose(\''+s+'\')">'+coin(s)+'<strong>'+pr(a.at(-1))+'</strong><span class="'+color(r)+'">'+(r>=0?'+':'')+pct(r)+'</span> <small>24ч</small>'+spark(a)+'</button>'
}))}

function chartBox(){return `<section><div class="between"><div class="row">${symSel()}${tabs({'1h':'1ч','4h':'4ч','1d':'1Д'},iv,'interval')}</div><div class="tabs"><button onclick="ema=!ema;render()" class="${ema?'on':''}">EMA</button><button onclick="zoom(16)">−</button><button onclick="zoom(-16)">+</button></div></div><div id="ohlc"></div><canvas id="chart" aria-label="Свечи и объём"></canvas><div class="between"><small>Время открытия · ${prefs.zone}</small><small>${ema?'<span class="gold">━ EMA 20</span>　<span class="blue">━ EMA 50</span>':'Объём'}</small></div></section>`}
function zoom(v){count=Math.min(128,Math.max(24,count+v));draw()}
function draw(mouse){
 const el=$('chart');if(!el)return;
 const w=el.clientWidth,H=el.clientHeight,ratio=window.devicePixelRatio||1,c=el.getContext('2d');el.width=w*ratio;el.height=H*ratio;c.scale(ratio,ratio);
 const all=D.bars[sym][iv],a=all.slice(-Math.min(count,Math.max(10,Math.floor((w-65)/4)))),n=a.length,W=w-64,dx=W/n,hi=Math.max(...a.map(b=>b[2])),lo=Math.min(...a.map(b=>b[3])),V=Math.max(...a.map(b=>b[5])),x=i=>(i+.5)*dx,y=p=>14+(hi-p)/(hi-lo||1)*(H-100),line=(x1,y1,x2,y2,col)=>{c.strokeStyle=col;c.beginPath();c.moveTo(x1,y1);c.lineTo(x2,y2);c.stroke()};
 c.font='11px Arial';c.fillStyle='#93a4bc';
 for(let i=0;i<=5;i++){let p=hi-(hi-lo)*i/5;line(0,y(p),W,y(p),'#223043');c.fillText(pr(p),W+5,y(p)+3)}
 for(let i=0;i<n;i+=Math.ceil(n/(w<500?4:7))){line(x(i),0,x(i),H-25,'#1b283a');c.fillText(iv==='1h'?date(a[i][0]).slice(-5):date(a[i][0],true),Math.max(0,x(i)-12),H-7)}
 a.forEach(([t,o,h,l,p,v],i)=>{const col=p>=o?'#39d5b1':'#fa647b';line(x(i),y(h),x(i),y(l),col);c.fillStyle=col;c.fillRect(x(i)-dx*.33,Math.min(y(o),y(p)),dx*.66,Math.max(1,Math.abs(y(o)-y(p))));c.globalAlpha=.45;c.fillRect(x(i)-dx*.33,H-25,dx*.66,-45*v/V);c.globalAlpha=1});
 if(ema)for(let k of [20,50]){let m=all.slice(0,k).reduce((s,b)=>s+b[4],0)/k;c.save();c.beginPath();c.rect(0,0,W,H-71);c.clip();c.beginPath();all.forEach((b,i)=>{if(i>=k)m+=2/(k+1)*(b[4]-m);if(i>=Math.max(k-1,all.length-n))c.lineTo(x(i-all.length+n),y(m))});c.lineWidth=1.5;c.strokeStyle=k===20?'#f5bf64':'#91afff';c.stroke();c.restore()}
 let p=a.at(-1)[4];c.setLineDash([3,4]);line(0,y(p),W,y(p),'#61bdb2');c.fillStyle='#56e2c4';c.fillRect(W,y(p)-10,64,20);c.fillStyle='#0b1927';c.fillText(pr(p),W+3,y(p)+4);
 let j=mouse==null?n-1:Math.min(n-1,Math.max(0,Math.floor(mouse/dx))),b=a[j];if(mouse!=null)line(x(j),0,x(j),H-24,'#b1bacc');
 $('ohlc').textContent=date(b[0])+'  O '+pr(b[1])+'  H '+pr(b[2])+'  L '+pr(b[3])+'  C '+pr(b[4])+'  V '+fmt(b[5],0);
 el.onpointermove=e=>draw(e.offsetX);el.onpointerleave=()=>draw()
}
window.addEventListener('resize',()=>draw());
function ranking(short=false){let list=D.scan.ranked.filter(x=>short||x.symbol.includes(query)).sort((a,b)=>b[short?'score':sortBy]-a[short?'score':sortBy]);
 return table(short?['Пара','Цена','Балл']:['Пара','Цена','Оборот, млн $','Спред, б.п.','Финансирование','Корр. BTC','Балл'],list.map(r=>tr([coin(r.symbol),pr(r.last),...short?[]:[fmt(r.quote_volume_24h/1e6),fmt(r.spread_bps),pct(r.last_funding_rate,4),fmt(r.btc_corr)],'<b class="up">'+fmt(r.score,1)+'</b>'],`data-s="1" onclick="sym='${r.symbol}';go(${short?0:3})"`)))}
const reasons={no_consensus:'Нет согласия по направлению',no_edge:'Нет преимущества перед 50%',low_confidence:'Вероятность близка к 50%',insufficient_dates:'Мало завершённых дат',too_few_models:'Меньше двух полезных моделей',disagreement:'Большой разброс оценок',consensus:'Модели согласны'};
function signals(){return '<div class="wrap">'+table(['Горизонт','Рост','Без роста','Решение','Основание'],Object.entries(horizons).map(([k,n])=>{let r=D.pred.hours[k][sym];return tr([n,pct(r.p_up),pct(1-r.p_up),pill(r.decision),r.reasons.map(x=>reasons[x]).join(' · ')])}))+'</div>'}
function dash(){return '<small>Закрытие за час · '+date(D.pred.as_of_ms)+' '+prefs.zone+'</small>'+prices()+'<div class="split">'+chartBox()+`<section class="compact"><div class="between"><h2>Рейтинг пар</h2><button class="link" onclick="go(1)">Сканер ↗</button></div><p>6 из ${D.scan.universe} · ${date(D.scan.as_of_ms).slice(-5)} ${prefs.zone}</p>${ranking(true)}<small>Балл из 100 · цены на момент сканирования</small></section></div><section><div class="between"><h2>Прогнозы · ${sym}</h2><button class="link" onclick="go(2)">По моделям ↗</button></div>${signals()}<p>50% при отсутствии весов — нейтральная оценка. HOLD означает пропуск.</p></section>`}
function analysis(){
 let f=D.tech[sym][iv];
 return chartBox()+grid([card('Тренд',trend[f.trend],iv),card('RSI · 14',fmt(f.rsi14)),card('ATR · 14',pr(f.atr14)),card('ADX · 14',fmt(f.adx14))])+'<div class="two">'+panel('Уровни',Object.entries(f.ema).map(([k,v])=>line('EMA '+k,pr(v))).join('')+line('Поддержка',pr(f.support20))+line('Сопротивление',pr(f.resistance20)))+panel('Индикаторы',line('MACD · гистограмма',fmt(f.macd.histogram,4))+line('Bollinger · границы',pr(f.bollinger20.lower)+' – '+pr(f.bollinger20.upper))+line('VWAP 20',pr(f.vwap20))+line('OBV',fmt(f.obv500,0))+line('Stoch RSI · K / D',fmt(f.stoch_rsi.k)+' / '+fmt(f.stoch_rsi.d))+line('Структура',trend[f.structure]||f.structure))+'</div>'
}
let localMode=false,localReport=null;
async function loadLocal(){
 localMode=true;localReport=null;error='';render();
 try{const r=await fetch('/ensemble/current');if(!r.ok)throw Error(String(r.status));localReport=await r.json()}
 catch(e){error=e.message==='404'?'Сначала запустите сканер и scan8.py.':'Не удалось получить расчёт из API.'}
 render()
}
let researchHours='8';
function study30(report){
 const rows=[], performance=[];
 for(const [symbol,row] of Object.entries(report.technical22)){
  if(!row.study30)continue;
  const {plan:p,total:t,periods}=row.study30;
  rows.push(tr([esc(symbol),pct(p.p_up),pill(p.side),pct(p.threshold,0),p.examples||'—',esc(p.reason)]));
  const a=t.adaptive;
  performance.push(tr([esc(symbol),fmt(t.brier,5),a.n,...periods.map(b=>fmt(b.adaptive.net,4)),fmt(a.net,4),fmt(a.net-a.costs,4)]));
 }
 const j=report.journal30;
 if(!rows.length&&!j)return '';
 const liveStats=!j?'':j.error?'<p>Не удалось обновить журнал прогнозов.</p>':
 grid([card('Записано',j.n),card('LONG / SHORT всего',j.signals),card('Проверено',j.done),card('Brier на новых данных',fmt(j.brier,5))]);
 return panel('Адаптивная модель · 12 часов','<p>Входы по этой модели включаются в Paper Trading. Порог применяется к более вероятному направлению.</p>'+
 table(['Пара','Оценка роста','Решение','Порог','Примеры','Основание'],rows)+
 '<h3>Прогнозы после установки</h3>'+liveStats+
 '<p>Проверка по трём полным свечам после записи. Первый итог через 12–16 часов при наличии котировок. Brier ниже 0,25 лучше постоянной оценки 50%.</p>'+
 '<details><summary>Проверка на истории · три периода по 50 дней</summary><p>Входы по 1 USDT. Итог после затрат и при удвоенных расходах на исполнение.</p>'+
 table(['Пара','Brier','Входы','I','II','III','Итог','Расходы ×2'],performance)+'</details>');
}
function study24(report){
 const labels={EMA:'EMA',MACD:'MACD',RSI:'RSI',combined:'Комбинация',selected:'Автоотбор'};
 const rows=[],details=[];
 for(const [symbol,x] of Object.entries(report.technical22)){
  const a=x.study24;
  if(!a)continue;
  if(a.error){rows.push(tr([esc(symbol),'—','Недостаточно данных','—','—','—']));continue}
  const p=a.plan;
  rows.push(tr([esc(symbol),pill(p.side),esc(labels[p.method]||p.reason),p.n??'—',pct(p.score),pct(p.mean,3)]));
  const metrics=Object.entries(a.total).map(([m,v])=>{
   const l=v.losses;
   return tr([labels[m],v.n,v.wins,...a.periods.map(b=>fmt(b[m].net,4)),fmt(v.net,4),fmt(v.net-v.costs,4),
    [l.direction||0,l.costs||0,l.funding||0].join(' / ')]);
  });
  details.push('<details><summary>'+esc(symbol)+' · сравнить методы</summary>'+table(['Метод','Входы','Плюс','I','II','III','Итог','Расходы ×2','Убытки¹'],metrics)+'</details>');
 }
 if(!rows.length)return '';
 return panel('Проверка стратегий · 12 часов','<p>Только наблюдение. Доля побед сглажена по прошлым сделкам того же направления. Это не вероятность следующей победы.</p>'+
 table(['Пара','Решение','Метод или причина','Примеры','Доля побед','Среднее после затрат'],rows)+
 '<p>Три периода по 50 дней от старого к новому. Итоги в USDT при номинале 1 USDT на вход. ¹ Причины убытков по порядку — движение цены, расходы, финансирование.</p>'+details.join(''));
}
function technical22(report){
 if(!report?.technical22)return '';
 const regimes={up:'Рост',down:'Снижение',range:'Боковой'};
 const rows=Object.entries(report.technical22).map(([symbol,x])=>tr([
  esc(symbol),regimes[x.regime],fmt(x.rsi,1),fmt(x.ema_gap,6),fmt(x.macd_hist,6),fmt(x.atr,6),
  pill(x.signals.trend),pill(x.signals.reversal),pill(x.signals.range_rsi),pill(x.signals.combined)]));
 const plans=Object.entries(report.technical22).filter(([,x])=>x.plan23).map(([symbol,{plan23:p}])=>
 tr([esc(symbol),pill(p.side),esc(p.reason),p.risk?fmt(p.risk,6):'—',p.reward?fmt(p.reward,6):'—']));
 return study30(report)+study24(report)+(plans.length?panel('Отбор и выходы · наблюдение','<p>Дистанции от следующей цены открытия в USDT на единицу актива. Срок до 12 часов. На Paper Trading не влияет.</p>'+
 table(['Пара','Сигнал','Причина','До стопа','До цели'],plans)):'')+panel('Стратегии · 12 часов','<p>По закрытым свечам 4 ч. Только наблюдение. Выбор горизонта выше относится к прогнозу ансамбля.</p>'+
 table(['Пара','Рынок','RSI','EMA 20 − 50','MACD · гист.','ATR','Тренд','Разворот','RSI в боковике','Комбинация'],rows));
}
function researchPanel(report){
 const title='Расширенный поиск · только наблюдение';
 if(!report)return panel(title,'<p>Ожидаем дополнительный расчёт. Повторно откройте рабочий расчёт API.</p>');
 if(report.error)return panel(title,'<p>Сбой расширенного поиска. Подробности в журнале сервера.</p>');
 const tabs21=['4','8','12','24'].map(k=>'<button class="'+(k===researchHours?'primary':'')+'" onclick="researchHours=this.value;render()" value="'+k+'">'+k+' ч</button>').join('');
 const entries=Object.entries(report.hours[researchHours]||{}).sort((a,b)=>
   Number(a[1].decision==='HOLD')-Number(b[1].decision==='HOLD')||
   Math.abs(b[1].p_up-.5)-Math.abs(a[1].p_up-.5));
 const rows=entries.map(([symbol,r])=>tr([esc(symbol),report.extra.includes(symbol)?'Дополнительная':'Основная',
   pct(r.p_up),pill(r.decision),r.reasons.map(k=>esc(reasons[k]||k)).join(' · ')]));
 return panel(title,'<div class="row controls">'+tabs21+'</div><p>Горизонт прогноза от последней закрытой свечи 4 ч. Сигналов — '+
 entries.filter(([,r])=>r.decision!=='HOLD').length+' из '+entries.length+'. Входы Paper и Demo по этой таблице отключены.</p>'+
 table(['Пара','Группа','Рост','Решение','Причины'],rows)+
 '<p>Пропущены из-за истории — '+esc(Object.keys(report.missing).join(', ')||'нет')+'</p>');
}
function forecasts(){
 const nav=online?'<div class="row controls"><button onclick="localMode=false;render()">Архив</button><button onclick="loadLocal()">Рабочий расчёт API</button></div>':'';
 if(localMode){
 if(!localReport)return nav+panel('Локальный ансамбль','<p>'+esc(error||'Загрузка…')+'</p>');
 let vals=Object.entries(localReport.hours[h]||{});
 const quality=localReport.comparison18?.[h];
 const rows=vals.map(([s,r])=>tr([esc(s),pct(r.p_up),pill(r.decision),
   r.shadow18?pct(r.shadow18.p_up):'—',r.dates,
   r.reasons.map(x=>esc(reasons[x]||x)).join(' · ')]));
 const stats=quality?panel('Сравнение прогнозов · '+horizons[h],
   line('Проверено прогнозов',quality.n)+line('Уникальных дат расчёта',quality.dates)+line('Ожидают результата',quality.pending)+
   (quality.n?line('Ошибка Бриера · основная модель',fmt(quality.baseline,6))+line('Ошибка Бриера · эксперимент',fmt(quality.candidate,6))+
   '<p>Меньше — лучше. Для постоянной оценки 50% ошибка равна 0,25. Учтены только прогнозы с обеими оценками и известным исходом.</p>':'<p>Ожидаем закрытых свечей для проверки.</p>')):'';
 return nav+period()+panel('Расчёт на '+date(localReport.as_of_ms)+' · '+prefs.zone,
   '<p>Входы Paper и Demo определяет основная модель. Экспериментальная оценка используется только для сравнения.</p>'+
   table(['Пара','Рост','Решение','Эксперимент · рост','Дат для весов','Причины'],rows)+
   '<p>Недостаточно истории для пар — '+esc(Object.keys(localReport.missing).join(', ')||'нет')+'</p>')+researchPanel(localReport.research21)+technical22(localReport.research21)+stats;
 }

 let r=D.pred.hours[h][sym];
 return nav+'<div class="between controls">'+symSel()+period()+'</div>'+grid([card('Решение',pill(r.decision)),card('Рост',pct(r.p_up)),card('Без роста',pct(1-r.p_up)),card('Дат для весов',r.dates)])+panel('Голоса ансамбля',table(['Метод','Оценка роста','Вес'],Object.entries(r.votes).map(([k,p])=>tr([{technical:'Технический',futures:'Фьючерсный',forest:'Случайный лес',arima:'ARIMA'}[k],pct(p),pct(r.weights[k])])) )+'<p>'+r.reasons.map(k=>reasons[k]).join(' · ')+'</p>')+panel('Все горизонты',signals())+'<p>Оценки экспериментальные. Без роста — снижение или неизменная цена.</p>'
}


function archiveSignals(){
 return '<div class="between controls">'+period()+select({'Все':'Все решения',LONG:'LONG',SHORT:'SHORT',HOLD:'HOLD'},selectedHistory,'selectedHistory=this.value;render()')+'</div>'+panel('Решения на снимке',table(['Пара','Рост','Решение','Причины'],symbols.filter(s=>selectedHistory==='Все'||D.pred.hours[h][s].decision===selectedHistory).map(s=>{let r=D.pred.hours[h][s];return tr([coin(s),pct(r.p_up),pill(r.decision),r.reasons.map(x=>reasons[x]).join(' · ')],`data-s="1" onclick="sym='${s}';go(2)"`)}))+'<p>Показаны только решения выбранного типа.</p>')+panel('Исполненные в симуляции · все горизонты',tradeTable('both'))
}
function tradeTable(which){
 let list=which==='both'?['prior','fresh']:[group],rows=[];
 for(let g of list){let open={};for(let e of D.runs[g][which==='both'?'ensemble':strategy].events){
 if(e.event==='entry')open[e.symbol]=e;
 if(e.event==='exit'){let a=open[e.symbol];if(which!=='both'||selectedHistory==='Все'||a.side===selectedHistory)rows.push([a.ms,tr([date(a.ms),e.symbol,pill(a.side),fmt(a.fill,4),fmt(e.fill,4),'<span class="'+color(e.net)+'">'+fmt(e.net,4)+'</span>',esc(e.reason)])])}}}
 return '<div class="hist">'+table(['Вход','Пара','Сторона','Цена входа','Выход','Итог, USDT','Причина'],rows.sort((a,b)=>b[0]-a[0]).map(x=>x[1]))+'</div><p>Сделок: '+rows.length+'. Итог после расходов.</p>'
}
function selection(){return '<div class="between controls">'+select({fresh:'ATOM · NEAR · UNI',prior:'LINK · AVAX · DOT'},group,'group=this.value;render()')+select(labels,strategy,'strategy=this.value;render()')+'</div>'}
function equity(a,dd=false){let peak=50;if(dd)a=a.map(v=>{peak=Math.max(v,peak);return 100*(v/peak-1)});
 let lo=Math.min(...a),hi=Math.max(...a),pts=a.map((v,i)=>i*800/(a.length-1)+','+(145-130*(v-lo)/(hi-lo||1))).join(' ');
 return `<p>${fmt(lo)} — ${fmt(hi)} ${dd?'%':'USDT'}</p><svg viewBox="0 0 800 160" width="100%" height="180" preserveAspectRatio="none"><polygon points="0,160 ${pts} 800,160" fill="${dd?'#ff7788':'#56e2c4'}" opacity=".08"/><polyline points="${pts}" fill="none" stroke="${dd?'#ff7788':'#56e2c4'}" stroke-width="2"/></svg><div class="between"><small>${date(D.back.start,true)}</small><small>${date(D.back.end,true)}</small></div>`}
function portfolio(){
 let m=D.back.groups[group].results[strategy],a=D.runs[group][strategy].curve;
 return selection()+grid([card('Баланс',fmt(m.final)+' USDT','Старт 50 USDT'),card('Доходность',pct(m.total_return)),card('Закрыто',m.trades),card('Открыто',0,'Конец симуляции')])+panel('Капитал',equity(a))+panel('Просадка',equity(a,true))+panel('Расходы, USDT',line('Комиссии',fmt(m.fees,4))+line('Проскальзывание',fmt(m.slippage,4))+line('Финансирование',fmt(m.funding,4)))
}
function backtest(){
 let m=D.back.groups[group].results;
 return portfolio()+panel('Сравнение стратегий',table(['Метод','Сделки','Доход','Просадка','Победы','Sharpe','Sortino'],Object.keys(labels).map(k=>{let r=m[k];return tr([labels[k],r.trades,pct(r.total_return),pct(r.max_drawdown_fraction),pct(r.win_rate),fmt(r.sharpe),fmt(r.sortino)])})))+'<p>Устойчивое преимущество на этих данных не подтверждено.</p>'+(online?'<a class="up" href="/backtest/chart" target="_blank">Все 46 сценариев ↗</a>':'')
}
let learningLocal=online, learningState=null, learningBusy=false, learningError='';
async function readLearning(){
 if(!online||learningBusy)return;
 learningLocal=true;learningBusy=true;learningError='';render();
 try{
  const r=await fetch('/learning/current',{cache:'no-store',signal:AbortSignal.timeout(15000)});
  if(!r.ok)throw Error('HTTP '+r.status);
  learningState=await r.json()
 }catch{learningState=null;learningError='Не удалось загрузить журнал. Проверьте локальный сервер.'}
 finally{learningBusy=false;if(page===8)render()}
}
function learning(){
 if(!online)return learningArchive();
 const nav='<div class="row controls"><button onclick="readLearning()">Обновить журнал Ubuntu</button><button onclick="learningLocal=false;render()">Архив эксперимента</button></div>';
 if(!learningLocal)return nav+learningArchive();
 const a=learningState?.hours?.[h], d=a?.live19, top=nav+period();
 if(learningBusy||learningError)return top+panel('Журнал Ubuntu',esc(learningError||'Загрузка…'));
 if(!d)return top+panel('Журнал Ubuntu','<p>Ожидаем первый рабочий расчёт v0.19 для этого горизонта.</p>');
 const phase=a.monitor?'Проверка после замены':a.shadow?'Испытание кандидата':'Накопление данных';
 const count=a.shadow?a.trial_dates:Math.min(60,a.trained_dates), target=a.monitor?20:a.shadow?40:60;
 const events={train:'Обучен кандидат',drift:'Изменение данных',promote:'Кандидат выбран',reject:'Кандидат отклонён',rollback:'Откат',retain:'Проверка пройдена'};
 const scores=(name,s)=>tr([esc(name),s.n,fmt(s.base,6),fmt(s.learned,6),fmt(s.adaptive,6),s.bias==null?'—':fmt(100*s.bias,2)]);
 const groups=[scores('Все пары',d),scores('Обычный рынок',d.regimes.normal),scores('Высокая волатильность',d.regimes.volatile),...Object.entries(d.symbols).map(([k,s])=>scores(k,s))];
 return top+grid([card('Проверено',d.n,d.dates+' дат'),card('Ожидают исхода',d.pending),card('Изменённых оценок',d.adjusted,'с известным исходом'),card('Вес модели',pct(a.trust19.weight),a.trust19.dates+' дат проверки')])+
 panel('Самообучение · '+horizons[h],line('Обновлено',date(a.updated)+' · '+esc(prefs.zone))+line('Версия в эксперименте',esc(a.active))+line('Кандидат / резерв',esc(a.shadow||'—'))+line(phase,count+' / '+target)+line('Изменение данных',a.drift?'Обнаружено':'Нет предупреждения')+'<p>Обучение использует и старый журнал. Ниже учтены только оценки, записанные с v0.19 до получения исхода. Решения Paper и Demo остаются за основной моделью.</p>')+
 (d.latest.length?panel('Последний прогноз · '+date(d.latest[0].ms),table(['Пара','Основная','Обученная','С учётом ошибок','Вес при расчёте'],d.latest.map(r=>tr([esc(r.symbol),pct(r.p_up),pct(r.active_p),pct(r.adaptive_p),pct(r.weight)])))):'')+
 (d.n?panel('Ошибка Бриера',table(['Группа','Прогнозы','Основная','Обученная','С учётом ошибок','Смещение, п.п.'],groups)+'<p>Меньше — лучше. Положительное смещение означает, что итоговая оценка завышала частоту роста.</p>')+
 panel('Самые большие ошибки вероятности',table(['Дата','Пара','Решение','Основная','С учётом ошибок','Факт'],d.worst.map(r=>tr([date(r.ms),esc(r.symbol),esc(r.decision),pct(r.p_up),pct(r.adaptive_p),r.actual?'Рост':'Без роста'])))+'<p>HOLD означает пропуск входа. Таблица оценивает прогноз движения цены.</p>'):panel('Оценка качества','<p>Для сравнения нужны цены закрытия в начале и конце горизонта.</p>'))+
 (a.events.length?panel('События обучения',table(['Время','Событие','Версия','Вторая версия'],a.events.slice(-10).reverse().map(e=>tr([date(e.ms),esc(events[e.event]||e.event),esc(e.version||e.active),esc(e.shadow||'—')])))):'')
}
function learningArchive(){
 let a=D.learning.hours[h],d=a.diagnostics;
 return period()+grid([card('Прогнозов',d.n),card('Новых версий',Object.keys(a.versions).length-1),card('Brier · исходный',fmt(d.base_brier,6)),card('С обновлениями',fmt(d.brier,6))])+panel('Проверка · AAVE, ETC, FIL',line('Активная версия в эксперименте',a.active)+line('Кандидат',a.shadow||'Нет')+line('Дат обучения',a.trained_dates)+line('Сдвиг в конце опыта',a.drift?'Обнаружен':'Нет')+'<p>Чем меньше Brier, тем лучше. Изменения не применяются к основному ансамблю.</p>')+panel('Причины пропуска',Object.entries(d.reasons).filter(([k])=>k!=='consensus').map(([k,n])=>line(reasons[k],n)+'<div class="track"><i style="width:'+100*n/d.n+'%"></i></div>').join(''))+(online?'<a href="/learning/dashboard" class="up" target="_blank">Журнал замен ↗</a>':'')
}
let riskValues=[50,.5,1.5,5,2,2],riskLabels=['Капитал, USDT','На сделку, USDT','На сутки, USDT','Просадка, USDT','Плечо · 1 или 2','Позиций · 1 или 2'];
function risk(){
 return '<div class="two">'+panel('Параметры симуляции','<p>Калькулятор для виртуального счёта. Архивные сделки не изменяются.</p><form id="risk" onsubmit="calculate(event)">'+riskLabels.map((l,i)=>'<label>'+l+'<input required type="number" min="'+(i<4?'.01':'1')+'" max="'+(i<4?'1000000':'2')+'" step="'+(i<4?'.01':'1')+'" value="'+riskValues[i]+'"></label>').join('')+'<button class="primary">Рассчитать</button></form>')+panel('Ограничения','<div id="calc"></div>')+'</div>'+panel('Условия модели',line('Стоп / цель','2 ATR / 2R')+line('Комиссия / проскальзывание','0,05% / 0,02%')+line('Порог корреляции','0,80')+'<p>Разрывы цены и финансирование могут увеличить фактический убыток.</p>')
}
function calculate(e){e?.preventDefault();let v=[...document.querySelectorAll('#risk input')].map(x=>+x.value),[c,t,d,m,l,n]=v;
 if(!(0<t&&t<=d&&d<=m&&m<=c)){ $('calc').textContent='Проверьте порядок лимитов: сделка ≤ сутки ≤ просадка ≤ капитал.';return}
 riskValues=v;$('calc').innerHTML=line('Максимальный номинал',fmt(c*l)+' USDT')+line('Риск на сделку',pct(t/c))+line('Риск '+n+' позиций',fmt(Math.min(t*n,d))+' USDT')+line('Дневной лимит',pct(d/c))+line('Порог от начального капитала',fmt(c-m)+' USDT')+line('Цель при полном риске',fmt(2*t)+' USDT')
}
let scope='archive',system=null;
function scanner(){
 return '<div class="between controls"><input aria-label="Поиск" placeholder="Поиск пары" value="'+esc(query)+'" oninput="query=this.value.toUpperCase();$(\'scanlist\').innerHTML=scanlist()">'+(online?tabs({archive:'Архив',market:'Котировки API'},scope,'changeScope'):'')+(scope==='archive'?select({score:'По рейтингу',quote_volume_24h:'По обороту',volatility_4h_pct:'По волатильности'},sortBy,'sortBy=this.value;render()'):'')+'</div><div id="scanlist">'+scanlist()+'</div>'
}
function changeScope(k){scope=k;query='';render();if(k==='market')refreshData()}
function scanlist(){
 if(scope==='market')return !live?panel('Биржевые данные','<p>Нет полученного снимка.</p>'):panel('USDT · '+date(live.as_of_ms),'<div class="hist">'+table(['Пара','Последняя','Маркировка','Оборот, млн $','Ставка'],live.contracts.filter(x=>x.quote==='USDT'&&x.symbol.includes(query)).sort((a,b)=>b.quote_volume_24h-a.quote_volume_24h).map(r=>tr([esc(r.symbol),fmt(r.last,6),fmt(r.mark,6),fmt(r.quote_volume_24h/1e6),pct(r.last_funding_rate,4)])))+'</div>');
 return panel('Лидеры · '+D.scan.universe+' проверенных пар',ranking()+'<p>Нажмите на строку для технического анализа. Балл оценивает пригодность пары для анализа.</p>')+panel('Вне отбора','<div class="hist">'+table(['Пара','Причина','Первичный балл'],D.scan.excluded.filter(x=>x.symbol.includes(query)).map(r=>tr([esc(r.symbol),r.reason==='wide_spread'?'Широкий спред':'Ниже порога',fmt(r.screen_points)])))+'</div>')
}
function activityPanel(a){
 if(!a)return '';
 return panel('Paper Trading · последние 24 часа',
 line('Анализ',esc(a.message))+line('Последняя обработка сигналов',a.last?date(a.last):'—')+
 line('Расчётов обработано',a.batches)+line('Кандидатов на вход',a.candidates)+
 line('Входы / отказы',a.entries+' / '+a.rejects))
}
function monitor(){
 return activityPanel(system?.activity)+panel('Состояние терминала',line('Источник',online?'Локальный сервис':'Автономный файл')+line('API',system?(system.status==='ok'?'Доступен':'Проверьте процессы'):online?'Нет проверки':'Не подключён')+line('Фоновые задачи',system?system.workers+' / 3':'—')+line('Копия базы',system?.backup_ms?date(system.backup_ms):'Нет данных')+line('Реальная торговля','Отключена')+line('Последняя котировка API',live?date(live.as_of_ms):'Нет')+line('Ошибка обновления',esc(error||'Нет')))+(online?panel('Рабочие данные','<p>Доступны при запуске соответствующих модулей.</p>'+['scanner','ensemble/current','learning/current','docs'].map(x=>'<a class="link" target="_blank" href="/'+x+'">/'+x+' ↗</a>').join(' ')):'')
}
function save(){try{localStorage.quant12=JSON.stringify(prefs)}catch{}render()}
function settings(){return panel('Отображение',line('Часовой пояс',select({UTC:'UTC','Asia/Almaty':'Астана · UTC+5'},prefs.zone,'prefs.zone=this.value;save()'))+line('Обновление котировок',online?select({off:'Вручную',yes:'Каждые 60 с'},prefs.auto?'yes':'off',"prefs.auto=this.value==='yes';save()"):'Только в локальном сервисе')+'<p>Автообновление работает на вкладке котировок в сканере. Исторические отчёты остаются неизменными.</p>')+panel('Версия 0.85.0','<p>Сервис запускается по адресу http://127.0.0.1:8000. Анализ доступен без ключей. Ордера доступны только в Demo после отдельного запуска.</p>')}
let paperState=null,paperError='',paperBusy=false;
async function paperUpdate(cmd){
 if(!online||paperBusy)return;
 if(cmd==='adaptive'&&!confirm('Разрешить новые виртуальные входы по адаптивной модели на 12 часов? Активная Demo с этим источником может повторять новые входы.'))return;
 if(cmd==='stop'&&!confirm('Закрыть все виртуальные позиции по последним сохранённым ценам и окончательно заблокировать этот счёт?'))return;
 paperBusy=true;
 try{
  const r=await fetch('/paper/'+(cmd||'status'),{method:cmd?'POST':'GET',headers:{'X-Paper':'virtual'},signal:AbortSignal.timeout(10000)});
  if(!r.ok)throw Error('HTTP '+r.status);
  paperState=await r.json();paperError='';
 }catch(e){paperError=esc(e.message)}
 finally{paperBusy=false;if(page===12)render()}
}
function paperPage(){
 if(!online)return panel('Виртуальный счёт','<p>Для постоянного счёта нужен локальный сервер. В этом файле доступны архивный портфель и проверка стратегий. Реальные ордера отключены.</p><button onclick="go(5)">Посмотреть архив</button>');
 const a=paperState;
 if(!a)return panel('Виртуальный счёт',paperError||'Подключение…');
 const modes={analysis:'Только анализ',running:'Виртуальная торговля',paused:'Пауза',stopped:'Заблокирован'};
 const states={idle:'Ожидание',scanning:'Сканирование рынка',forecasting:'Расчёт прогнозов',ready:'Снимок готов',error:'Ошибка. Повтор через 10 минут'};
 const button=(name,text,kind='')=>'<button class="'+kind+'" onclick="paperUpdate(\''+name+'\')">'+text+'</button>';
 const buttons=button('scan','Только анализ')+button('analysis','Остановить анализ и входы')+(a.mode==='stopped'?'':(a.mode==='running'?button('pause','Пауза'):(button('start','Ансамбль · Paper')+button('adaptive','Адаптивная · Paper 12 ч','primary')))+button('stop','Экстренная остановка','down'));
 const positions=Object.entries(a.positions);
 const batch=a.events.find(e=>e.event==='batch');
 const detail=batch?.holds?panel('Последний отбор · '+date(batch.ms),
 line('Оценок по парам и горизонтам',batch.evaluated)+line('Пар без истории',batch.missing)+line('Уникальных кандидатов',batch.candidates)+
 Object.entries(batch.holds).map(([k,n])=>line(esc(reasons[k]||k),n)).join('')+
 '<p>У одного HOLD может быть несколько причин. Отказы после отбора указаны в событиях.</p>'):'';
 const warn=paperError||a.problem||a.halt||(positions.length&&Date.now()-a.cursor>180000?'Котировки отстают':'');
 return panel('Автономный рынок · карьера и лаборатория','<a class="link" target="_blank" rel="noopener" href="/autonomous">Открыть карьеру и тесты LONG / SHORT ↗</a><p>Отдельный виртуальный эксперимент v0.85.0; основной счёт не изменяется.</p>')+panel('Импульсный тест · 30 минут · 50 виртуальных USDT','<a class="link" target="_blank" rel="noopener" href="/hour">Открыть тест LONG и SHORT и график TradingView ↗</a>')+activityPanel(a.activity)+panel('Источник входов',line('Выбран',a.source==='adaptive'?'Адаптивная · 12 ч':'Ансамбль')+line('Следующая свеча',date((Math.floor(Date.now()/14400000)+1)*14400000))+'<p>Для смены источника поставьте входы на паузу и дождитесь закрытия позиций. Demo включается отдельно.</p>')+panel('Виртуальный счёт · старт 50 USDT','<p>Сначала выберите «Только анализ» и посмотрите рабочий расчёт. Paper Trading использует только виртуальные средства.</p><div class="row">'+buttons+'</div>'+line('Режим',modes[a.mode])+line('Автоанализ',a.auto?states[a.analysis_status]:'Выключен')+line('Последняя обработанная минута',a.cursor?date(a.cursor):'—')+'<button class="link" onclick="go(2);loadLocal()">Открыть рабочий расчёт ↗</button>')+
 detail+(warn?'<div class="notice">Проверьте состояние · '+esc(warn)+'</div>':'')+
 grid([card('Баланс',fmt(a.cash)),card('Капитал',fmt(a.equity),'USDT'),card('Открытый результат',fmt(a.equity-a.cash,4)),card('Позиций',positions.length+' / 2')])+
 panel('Открытые позиции',positions.length?table(['Пара','Сторона','Количество','Вход','Цена','Стоп','Цель','P&L'],positions.map(([s,p])=>tr([esc(s),pill(p.d===1?'LONG':'SHORT'),fmt(p.q,6),fmt(p.entry,5),fmt(p.mark,5),fmt(p.stop,5),fmt(p.target,5),fmt(p.unrealized,4)]))):'<p>Открытых позиций нет. При HOLD счёт остаётся свободным.</p>')+
 panel('Издержки и просадка, USDT',line('Комиссии',fmt(a.fees,4))+line('Проскальзывание',fmt(a.slippage,4))+line('Финансирование',fmt(a.funding,4))+line('Максимальная просадка',fmt(a.drawdown,4)))+
 panel('Последние события','<div class="hist">'+table(['Время','Событие','Пара','Детали','Итог'],a.events.map(e=>tr([date(e.ms),({entry:'Вход',exit:'Выход',reject:'Отказ',control:'Режим',batch:'Сигналы'})[e.event],esc(e.symbol||'—'),esc(e.reason||e.side||String(e.candidates??'—')),fmt(e.net,4)])))+'</div>')+'<p>Пауза блокирует новые входы. Защитные выходы работают, пока сервер запущен. При аварийной остановке используется последняя сохранённая цена.</p>'
}
setInterval(()=>{if(page===12)paperUpdate()},10000);

let demoState=null,demoMessage='',demoAccount=null,demoBusy=false,demoDraft={symbol:'ETHUSDT',side:'BUY',price:'',quantity:'',capital:'50'},demoSeq=0;
async function demoCall(route){
 if(!online||(demoBusy&&route!=='mode/stop'))return;
 const execution=route.startsWith('execution/');
 if(execution&&!confirm(route==='execution/start'?'Запустить исполнение новых сигналов Paper Trading на отдельном счёте Binance Demo?':'Закрыть позиции бота на Binance Demo по рынку и остановить автоторговлю?'))return;
 let draft=route==='preview'||route==='check';
 if(draft){
 const form=$('demodraft');if(!form.reportValidity())return;
 demoDraft=Object.fromEntries(new FormData(form));demoDraft.symbol=demoDraft.symbol.trim().toUpperCase();
 if(route==='check'&&!confirm('Отправить параметры в Binance Demo для проверки без исполнения? Повторная проверка пары будет заблокирована на 4 часа.'))return;
 }
 const seq=++demoSeq;
 if(['account','mode/stop','mode/enable','status'].includes(route))demoAccount=null;
 demoBusy=true;demoMessage='Запрос к сервису…';render();
 try{
 async function requestDemo(route){
 const r=await fetch('/testnet/'+route,{method:execution||draft||route.startsWith('mode/')?'POST':'GET',headers:{...(execution?{'X-BQA-Execution':'demo-only'}:{}),'X-BQA-Demo':'testnet','Content-Type':'application/json'},body:draft?JSON.stringify(demoDraft):undefined,cache:'no-store',signal:AbortSignal.timeout(80000)});
 const x=await r.json();if(seq!==demoSeq)return;
 if(!r.ok)throw Error(typeof x.detail==='string'?x.detail:'Проверьте введённые значения');
 return x;
 }
 let x=await requestDemo(route);
 if(seq!==demoSeq)return;
 if(route==='mode/enable'){
   demoState=x;
   if(!x.enabled)throw Error('Testnet отключён');
   render();
   route='account';
   x=await requestDemo(route);
   if(seq!==demoSeq)return;
 }
 if(draft)demoMessage=(x.verified?'Binance подтвердил параметры.':'Локальные фильтры пройдены.')+' Номинал '+fmt(x.notional)+' USDT · шаг цены '+x.tick+' · шаг количества '+x.step+'. Сделка не открыта.';
 else if(route==='account'){demoAccount=x;demoMessage='Доступ к демосчёту подтверждён. Баланс и позиции получены.'}
 else {
   demoState=x;
   if(!x.enabled)demoAccount=null;
   demoMessage=x.server_ms?'Публичный сервер отвечает · '+date(x.server_ms):'';
 }
 }catch(e){
   if(seq===demoSeq){
     demoMessage=e.message;
     if(route==='account'||route==='status'||route==='mode/stop')demoAccount=null;
   }
 }
 finally{if(seq===demoSeq){demoBusy=false;if(page===13)render()}}
}
function demoSnapshot(account){
 const rows=account.positions.map(p=>{
   const side=p.side==='BOTH'?(Number(p.amount)>0?'LONG':'SHORT'):p.side;
   return tr([esc(p.symbol),esc(side),esc(p.amount),fmt(p.notional),fmt(p.pnl,4)]);
 });
 const balances=grid([
   card('Баланс USDT',fmt(account.balance)),
   card('Доступно USDT',fmt(account.available)),
   card('Маржинальный баланс USDT',fmt(account.margin_balance)),
   card('Открытый результат USDT',fmt(account.unrealized_pnl,4))
 ]);
 return panel('Демосчёт Binance USDⓈ-M',
   line('Получено',date(account.synced_ms)+' · '+esc(prefs.zone))+
   balances+line('Маржа ордеров по счёту',fmt(account.margin_orders))+
   (rows.length?table(['Пара','Сторона','Количество','Номинал','P&L'],rows):'<p>Открытых позиций нет.</p>'));
}
function testnetPage(){
 if(!online)return panel('Binance Futures Testnet','<p>Доступен при запуске локального сервиса. Этот архивный файл не запрашивает ключи и не отправляет заявки.</p>');
 const on=demoState?.enabled, a=demoState?.automation;
 const rows=(a?.trades||[]).map(t=>tr([date(t.updated),esc(t.symbol),t.side==='BUY'?'LONG':'SHORT',esc(t.qty),esc(t.state),esc(t.note)]));
 function btn(route,text,cls=''){return '<button type="button" class="'+cls+'" onclick="demoCall(\''+route+'\')">'+text+'</button>'}
 function field(k,l){return '<label>'+l+'<input required name="'+k+'" value="'+esc(demoDraft[k])+'" oninput="demoDraft[this.name]=this.value" '+(k==='symbol'?'maxlength="28"':'type="number" min="0.0000000001" step="any"'+(k==='capital'?' max="50"':''))+'></label>'}
 return panel('Binance USDⓈ-M · Demo','<p>Реальный счёт отключён. Демо-ключи вводятся только в системное хранилище.</p><div class="row">'+btn('ping','Проверить публичный сервер')+(on?btn('account','Обновить баланс и позиции')+btn('mode/stop','Остановить Testnet','down'):btn('mode/enable','Включить Testnet и проверить доступ','primary'))+'</div>'+line('Приватные запросы',on?'Разрешены':'Отключены')+line('Сервер','demo-fapi.binance.com'))+
 '<div role="status" class="notice">'+esc(demoMessage||'Публичные проверки доступны без ключей. Лимит на одну проверку — 50 USDT.')+'</div>'+
 (a?panel('Автоторговля · только Demo',
 line('Режим',a.closing?'Закрытие позиций':a.running?'Включена':'Отключена')+
 (a.risk?.checked?line('Риск оценён',date(a.risk.checked))+
 line('Убыток за сутки UTC',fmt(a.risk.daily_loss)+' / '+fmt(a.risk.daily_limit)+' USDT')+
 line('Просадка от максимума',fmt(a.risk.drawdown)+' / '+fmt(a.risk.drawdown_limit)+' USDT')+
 (a.risk.halt?'<div class="notice">'+esc(a.risk.reason)+'</div>':''):'')+
 line('Последняя успешная сверка Demo',a.last_ok?date(a.last_ok):'—')+
 (a.recovering?line('Повтор после сбоя',date(a.retry_after)):'')+
 (a.unresolved&&!a.running?'<div class="notice">Проверьте незавершённые сделки Demo · '+a.unresolved+'</div>':'')+
 line('Последняя проверка',a.checked?date(a.checked):'—')+line('Состояние',esc(a.message))+
 '<p>Отдельный демосчёт · односторонний режим · плечо 1–2×. До двух позиций по 25 USDT расчётного номинала. Только новые входы Paper Trading. После перезапуска проверьте позиции и защиту вручную.</p><div class="row controls">'+
 (a.running?line('Источник Demo',a.source==='adaptive'?'Адаптивная · 12 ч':'Ансамбль'):'')+btn('status','Обновить статус')+(on&&!a.running?btn('execution/start','Запустить автоторговлю Demo','primary'):'')+
 (on?btn('execution/close','Закрыть позиции бота и остановить','down'):'')+'</div>'+
 (rows.length?table(['Обновлено','Контракт','Сторона','Количество','Статус','Детали'],rows):'<p>Заявок бота пока нет.</p>')):'')+
 (on&&demoAccount?demoSnapshot(demoAccount):'')+
 panel('Проверка LIMIT · GTC','<form id="demodraft" onsubmit="event.preventDefault();demoCall(\'preview\')">'+field('symbol','Контракт')+'<label>Сторона<select name="side" onchange="demoDraft.side=this.value"><option>BUY</option><option '+(demoDraft.side==='SELL'?'selected':'')+'>SELL</option></select></label>'+field('price','Цена, USDT')+field('quantity','Количество актива')+field('capital','Максимальный номинал, USDT')+'</form><div class="row controls" style="margin-top:18px">'+btn('preview','Проверить фильтры')+(on?btn('check','Проверить на Testnet','primary'):'')+'</div><p>Одна подписанная проверка на пару за 4 часа. Остановка блокирует новые приватные запросы. Открытые вручную позиции не затрагиваются.</p>');
}

function render(){
 $('title').textContent=names[page];[...$('nav').querySelectorAll('button')].forEach((b,i)=>b.classList.toggle('on',i===page));
 let market=page===1&&scope==='market',sim=[5,6,7,9].includes(page);
 $('mode').textContent=market?(live?(Math.abs(Date.now()-live.as_of_ms)<300000?'Снимок API':'Устарело'):'API'):sim?'Симуляция':page>=10?'Локально':'Архив';
 $('stamp').textContent=market?(live?date(live.as_of_ms):''):sim?(page===6?'':'23.07 — 20.12.2026'):page>=10?'':date(page===1?D.scan.as_of_ms:D.pred.as_of_ms)+' · '+prefs.zone;
 if(page===8&&learningLocal){$('mode').textContent='Журнал Ubuntu';$('stamp').textContent=''}
 if(page===2&&localMode){
 $('mode').textContent=localReport?(localReport.stale?'Устарело':'Снимок API'):'API';$('stamp').textContent='';
 }
 $('refresh').hidden=!online||(!market&&page!==10);$('refresh').disabled=busy;$('refresh').textContent=busy?'Загрузка…':'Обновить';
 $('alert').innerHTML=error&&(market||page===10)?'<div class="notice">'+esc(error)+'</div>':'';
 view.innerHTML=[dash,scanner,forecasts,analysis,archiveSignals,portfolio,risk,backtest,learning,()=>selection()+panel('Закрытые позиции',tradeTable('one')),monitor,settings,paperPage,testnetPage][page]();
 if(page===13)$('mode').textContent="Binance Demo";if(page===12)$('mode').textContent=online?'Виртуальный счёт':'Просмотр';if(page===6)calculate();draw()
}
async function refreshData(){
 if(!online||busy)return;
 busy=true;error='';let isMarket=page===1;render();
 try{let r=await fetch(isMarket?'/market/contracts':'/health',{signal:AbortSignal.timeout(60000)});if(!r.ok)throw Error('HTTP '+r.status);let data=await r.json();if(isMarket)live=data;else system=data}
 catch(e){error='Ошибка получения данных · '+e.message;if(!isMarket)system=null}
 finally{busy=false;render()}
}
setInterval(()=>{if(page===10)refreshData();if(page===1&&scope==='market'){if(prefs.auto)refreshData();else render()}},60000);
document.addEventListener('click',e=>{if(!e.target.closest('aside,.menu'))$('side').classList.remove('open')});render()
</script></html>

