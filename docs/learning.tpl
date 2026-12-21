<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Binance Quant AI · Проверка версий</title>
<style>
*{box-sizing:border-box}body{background:#f1f4f6;color:#193148;font:15px/1.55 system-ui;margin:0}main{max-width:1020px;margin:auto;padding:28px 16px}small{color:#08685a;font-weight:bold;letter-spacing:1.5px}h1{font-size:clamp(25px,4vw,36px);letter-spacing:-1px;margin:6px 0}p{color:#4e6576;margin:6px 0 16px}section,article{background:white;border:1px solid #dfe6ea;border-radius:14px;padding:18px;margin:12px 0}section{overflow:auto}h2{font-size:18px;margin:0 0 12px}table{border-collapse:collapse;width:100%;white-space:nowrap}td,th{padding:9px;text-align:right;border-bottom:1px solid #e1eaf0}td:first-child,th:first-child{text-align:left}th{font-size:13px;color:#527084}td{font-variant-numeric:tabular-nums}button{border:1px solid #b3c7ce;border-radius:20px;background:white;font:inherit;padding:7px 14px;margin:4px 4px 4px 0;cursor:pointer}button.on{background:#0c655a;color:white}aside{background:#fff2d5;border-left:4px solid #cb8a21;padding:14px;margin:16px 0}div.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(144px,1fr));gap:10px}b{display:block;font-size:25px}.track{background:#e4eaee;border-radius:6px;margin:3px 0 10px;overflow:hidden}.track i{display:block;height:9px;background:#118474}footer{font-size:13px}#events{max-height:310px;overflow:auto}
</style><main><small>BINANCE QUANT AI / 11</small><h1>Как менялось качество прогнозов</h1>
<p>Историческая проверка · AAVE, ETC, FIL · 23 июля — 20 декабря 2026 · без торговли</p>
<aside>На 4 часа обновления ухудшили итоговый Brier. На остальных горизонтах исходная модель сохранилась. Меньший Brier означает меньшую ошибку вероятности.</aside>
<section><h2>Сравнение по горизонтам</h2><table><thead><tr><th>Период</th><th>Прогнозы</th><th>Даты</th><th>Исходный Brier</th><th>С обновлениями</th><th>Версия в конце</th></tr></thead><tbody id="summary"></tbody></table></section>
<nav id="tabs"></nav><div class="stats" id="stats"></div><section><h2>Почему модель воздержалась</h2><div id="reasons"></div><p>Один прогноз может иметь несколько причин. Числа относятся к исходному ансамблю.</p></section>
<section><h2>Сравнение версий по времени</h2><p id="status"></p><div id="events"></div></section>
<footer>Сравниваются прогнозы на момент их выпуска. Последняя версия не пересчитывает прошлые решения. Замену проверяли на 40 датах, затем ещё 20 дат следили за ухудшением. Для новой версии требуется не менее 60 завершённых дат обучения. Предупреждения о сдвиге показывают изменение ошибок или частоты роста.</footer></main>
<script>
const data=LEARNING_JSON.hours,$=id=>document.getElementById(id),labels={'4':'4 часа','24':'Сутки','168':'Неделя','720':'30 дней'},fmt=n=>n==null?'—':n.toFixed(6).replace('.',',');
const reasons={low_confidence:'Вероятность близка к 50%',too_few_models:'Недостаточно моделей с положительным весом',no_consensus:'Нет согласия по направлению',no_edge:'Нет преимущества над 50%',disagreement:'Оценки слишком расходятся',insufficient_dates:'Недостаточно дат'};
const events={train:'Обучение',promote:'Замена',reject:'Отказ',rollback:'Откат',retain:'Сохранение',drift:'Предупреждение о сдвиге'};
function show(h){
 const a=data[h],d=a.diagnostics;
 for(const b of $('tabs').children)b.className=b.value===h?'on':'';
 $('stats').innerHTML=[['Новых версий',Object.keys(a.versions).length-1],['Замен',a.events.filter(e=>e.event==='promote').length],['LONG',d.sides.LONG.n],['SHORT',d.sides.SHORT.n],['HOLD',d.sides.HOLD.n]].map(([l,n])=>'<article>'+l+'<b>'+n+'</b></article>').join('');
 $('reasons').innerHTML=Object.entries(d.reasons).filter(([k])=>reasons[k]).sort((a,b)=>b[1]-a[1]).map(([k,n])=>reasons[k]+' · '+n+'<div class="track"><i style="width:'+100*n/d.n+'%"></i></div>').join('');
 $('status').textContent=a.shadow?'Текущая проверка '+a.shadow+' · '+a.trial_dates+' из '+(a.monitor?20:40)+' дат':'Накоплено '+a.trained_dates+' из 60 дат для обучения';
 $('events').innerHTML=a.events.length?'<table><tr><th>Время UTC</th><th>Событие</th><th>Версия</th><th>Текущий Brier</th><th>Сравниваемый Brier</th></tr>'+a.events.slice().reverse().map(e=>'<tr><td>'+new Date(e.ms).toISOString().slice(0,16).replace('T',' ')+'</td><td>'+events[e.event]+'</td><td>'+(e.version||e.shadow||e.active)+'</td><td>'+fmt(e.active_brier)+'</td><td>'+fmt(e.shadow_brier)+'</td></tr>').join('')+'</table>':'Обучение ещё не запускалось.';
}
for(const [h,a] of Object.entries(data)){
 const tr=$('summary').insertRow();for(const v of [labels[h],a.diagnostics.n,a.test_dates,fmt(a.diagnostics.base_brier),fmt(a.diagnostics.brier),a.active])tr.insertCell().textContent=v;
 const b=document.createElement('button');b.value=h;b.textContent=labels[h];b.onclick=()=>show(h);$('tabs').append(b)
}show('4')
</script></html>
