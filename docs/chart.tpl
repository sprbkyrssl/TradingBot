<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Binance Quant AI · Историческая проверка</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f3f5f7;color:#172d40;font:15px/1.5 system-ui,sans-serif}main{max-width:1110px;margin:auto;padding:32px 20px}header,section,.metrics{display:flex;gap:14px;flex-wrap:wrap;align-items:center;justify-content:space-between}small{letter-spacing:1.7px;font-weight:700;color:#106856}h1{font-size:clamp(24px,4vw,36px);letter-spacing:-1.2px;margin:5px 0}p{color:#546578;margin:6px 0 16px}select{max-width:100%;font:inherit;border:1px solid #bccad4;padding:10px;background:white;border-radius:9px;color:inherit}.box,article{background:white;border:1px solid #dce4eb;border-radius:14px;padding:18px;margin:8px 0}.metrics article{flex:1;min-width:142px;color:#526478}strong{display:block;color:#132e42;font-size:24px;font-variant-numeric:tabular-nums}canvas{display:block;width:100%;height:310px;touch-action:pan-y}h2{font-size:19px;margin:3px 0 10px}#hint{color:#126b61;font-variant-numeric:tabular-nums}table{white-space:nowrap;border-collapse:collapse;width:100%}th,td{padding:10px 12px;text-align:right;border-bottom:1px solid #ecf0f3;font-variant-numeric:tabular-nums}th{font-size:13px;color:#53687c}td:first-child,th:first-child{text-align:left}tr.active{background:#dcf5ee}tbody tr{cursor:pointer}tbody tr:hover{background:#edf5fc}.scroll{overflow:auto}.note{border-left:4px solid #c68d2f;background:#fff8e8;padding:14px;margin:14px 0}footer{font-size:13px;color:#58687a}@media(max-width:600px){main{padding:15px 10px}.metrics{gap:6px}.metrics article{margin:2px 0;padding:12px}strong{font-size:20px}.box{padding:10px}canvas{height:230px}}
</style><main><header><div><small>BINANCE QUANT AI　/　10</small><h1>Историческая проверка</h1></div><select id="group" aria-label="Группа"><option value="fresh">Новые · ATOM, NEAR, UNI</option><option value="prior">Прежние · LINK, AVAX, DOT</option></select></header>
<p>23 июля — 20 декабря 2026 · 4-часовые свечи · 50 USDT на каждый сценарий</p>
<section><select id="scenario" aria-label="Сценарий"></select><span>Виртуальный счёт · без реальных ордеров</span></section><div class="metrics" id="cards"></div>
<div class="box"><section><h2>Капитал, USDT</h2><div id="hint"></div></section><canvas id="plot" aria-label="Капитал на закрытии каждой свечи"></canvas><p id="summary"></p></div>
<div class="note" id="note"></div>
<div class="box"><h2>Сравнение сценариев</h2><p>Выберите строку для просмотра графика. Прочерк означает, что показатель не определён.</p>
<div class="scroll"><table><thead><tr><th>Сценарий</th><th>Сделки</th><th>Доход</th><th>Просадка</th><th>Победы</th><th>Profit Factor</th><th>Sharpe</th><th>Sortino</th><th>Восстановление</th><th>USDT / сделку</th><th>Убытков подряд</th></tr></thead><tbody id="rows"></tbody></table></div></div>
<footer>Просадка рассчитана по закрытиям. Sharpe и Sortino приведены к году с нулевым ориентиром. Варианты расходов меняют комиссию и проскальзывание, финансирование сохраняется. Остановка по лимиту просадки блокирует дальнейшие входы. Интервалы в предупреждении относятся только к базовому ансамблю и получены повторной выборкой недельных блоков. Прошлые результаты не гарантируют будущих.</footer></main>
<script>
const report=REPORT_JSON, curves=CURVES_JSON;
const $=id=>document.getElementById(id), group=$('group'), sel=$('scenario'), plot=$('plot');
const names={ensemble:'Ансамбль',equal:'Равные веса',momentum:'Импульс 24 ч',cash:'Без сделок',LONG:'Только LONG',SHORT:'Только SHORT','4':'4 часа','24':'24 часа','168':'7 дней','720':'30 дней','stop1.5':'Стоп 1,5 ATR',stop3:'Стоп 3 ATR','target1.5':'Цель 1,5R',target3:'Цель 3R'};
const label=k=>names[k]||names[k.split('_')[0]]+' · расходы ×'+k.slice(-1);
const fmt=(v,n=2)=>v==null?'—':v.toFixed(n).replace('.',','), pct=v=>v==null?'—':fmt(v*100)+'%';
const keys=['ensemble','equal','momentum','cash',...Object.keys(report.groups.fresh.results).filter(k=>!['ensemble','equal','momentum','cash'].includes(k))];
for(const k of keys)sel.add(new Option(label(k),k));
function draw(pos){
 const data=curves[group.value][sel.value],w=plot.clientWidth,h=plot.clientHeight,d=devicePixelRatio||1;
 plot.width=w*d;plot.height=h*d;const c=plot.getContext('2d');c.scale(d,d);
 const lo=Math.floor(Math.min(...data)-.1),hi=Math.ceil(Math.max(...data)+.1),X=i=>54+(w-72)*i/(data.length-1),Y=v=>12+(h-46)*(hi-v)/(hi-lo);
 c.font='12px system-ui';c.fillStyle='#526478';
 for(let i=0;i<=4;i++){let v=lo+(hi-lo)*i/4;c.fillText(fmt(v),3,Y(v)+4);c.fillStyle='#e6edf1';c.fillRect(52,Y(v),w-64,1);c.fillStyle='#526478'}
 const date=i=>new Date(report.start+i*report.step).toISOString();
 let ticks=w<500?3:5;
 for(let j=0;j<=ticks;j++){let i=Math.round(j*(data.length-1)/ticks);c.fillText(date(i).slice(5,10).split('-').reverse().join('.'),X(i)-17,h-9)}
 c.setLineDash([5,5]);c.strokeStyle='#8094a6';c.beginPath();c.moveTo(X(0),Y(50));c.lineTo(X(data.length-1),Y(50));c.stroke();c.setLineDash([]);
 c.strokeStyle='#07816f';c.lineWidth=2;c.beginPath();data.forEach((v,i)=>c.lineTo(X(i),Y(v)));c.stroke();
 const i=pos==null?data.length-1:Math.max(0,Math.min(data.length-1,Math.round((pos-54)/(w-72)*(data.length-1))));
 c.fillStyle='#093654';c.fillRect(X(i),10,1,h-42);c.beginPath();c.arc(X(i),Y(data[i]),4,0,Math.PI*2);c.fill();
 $('hint').textContent=date(i).slice(0,16).replace('T',' ')+' UTC · '+fmt(data[i],3);
}
function render(){
 const r=report.groups[group.value].results,m=r[sel.value],ci=r.ensemble.bootstrap_net95['7'];
 $('cards').innerHTML=[['Баланс, USDT',fmt(m.final)],['Доходность',pct(m.total_return)],['Макс. просадка',pct(m.max_drawdown_fraction)],['Сделок',m.trades]].map(a=>'<article>'+a[0]+'<strong>'+a[1]+'</strong></article>').join('');
 $('summary').textContent='Комиссии '+fmt(m.fees,3)+' · Проскальзывание '+fmt(m.slippage,3)+' · Финансирование '+fmt(m.funding,3)+' USDT'+(m.halt?' · Остановка по лимиту риска':'');
 $('note').textContent='Базовый ансамбль. Ориентировочный 95%-й интервал результата от '+fmt(ci[0])+' до '+fmt(ci[1])+' USDT включает ноль. '+(group.value==='fresh'?'Все 21 сделки были SHORT.':'Всего 6 сделок.');
 $('rows').replaceChildren();
 for(const k of keys){const a=r[k],tr=$('rows').insertRow();if(k===sel.value)tr.className='active';tr.onclick=()=>{sel.value=k;render()};for(const v of [label(k),a.trades,pct(a.total_return),pct(a.max_drawdown_fraction),pct(a.win_rate),fmt(a.profit_factor),fmt(a.sharpe),fmt(a.sortino),fmt(a.recovery),fmt(a.expected_value,3),a.consecutive_losses])tr.insertCell().textContent=v}
 draw();
}
group.onchange=sel.onchange=render;plot.onpointermove=e=>draw(e.offsetX);plot.onpointerleave=()=>draw();window.onresize=()=>draw();render();
</script></html>
