'use strict';
const $=id=>document.getElementById(id);
const auth=location.hash.slice(1)||sessionStorage.getItem('jade')||'';
if(auth){sessionStorage.setItem('jade',auth);history.replaceState(null,'','/')}
const money=v=> v==null?'—':(v<0?'−':'')+'¥'+(Math.abs(v)/100).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2});
const dtime=(t,short=false)=>t?new Date(t*1000).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',...(short?{}:{second:'2-digit'}),hour12:false}):'—';
const esc=t=>String(t??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const dbl=v=>Math.round(100*Number(v));
const fee=(v,r)=>Math.ceil(v*r/10000);
const tx=(v,n,f,draw)=>{
  let service=n*fee(v,f.sell), wallet=n*v-service;
  let base=wallet-fee(wallet,f.extra), w=f.withdraw?Math.max(f.minimum,fee(base,f.withdraw)):0;
  if(f.round) w=100*Math.ceil(w/100);
  let after=Math.max(0,base-w);
  return {service,wallet,after,net:draw?after:wallet};
};
const labels={trim:'减仓卖出',roll:'滚仓卖出',buy:'买回',finish:'转为减仓',settle:'确认到账'};
let state,init=false,tab='main',timeout,editing=0,checking=false,saving=false;
function toast(t){
  const active=document.querySelector('dialog[open] form');
  if(active){
    let node=active.querySelector('.formError');
    if(!node){node=document.createElement('div');node.className='formError';active.querySelector('button[type=submit]').before(node)}
    node.textContent=t;return;
  }
  clearTimeout(timeout);$('toast').textContent=t;$('toast').hidden=false;
  timeout=setTimeout(()=>$('toast').hidden=true,4500);
}
async function api(route,v=null,csv=false){
  let opt={headers:{'X-Jade':auth},cache:'no-store'};
  if(v!==null){opt.headers['Content-Type']='application/json';opt.method='POST';opt.body=JSON.stringify({version:state.version,...v})}
  const r=await fetch('/'+route,opt);
  if(csv&&r.ok)return await r.blob();
  let obj=await r.json();
  if(!r.ok)throw Error(obj.errorMsg||'请求被拒绝，请从本次启动窗口打开页面。');
  return obj;
}
function go(t){
  if(!state)return;
  if(t==='config'&&tab!=='config')fillSettings();
  tab=t;
  for(let el of document.querySelectorAll('main>section'))el.hidden=el.id!==t;
  for(let b of document.querySelectorAll('nav button'))b.classList.toggle('on',b.dataset.go===t);
  if(t==='calc'){calc();membership()}
  if(t==='split'){
    const a=state.signal.advice;
    if(a.kind==='roll'){
      $('depthN').value=a.n;
      $('depthFloor').value=(a.facts.bottom/100).toFixed(2);
      invalidatePlan();
    }else if(!levelsSince){
      $('depthN').value=Math.min(state.cfg.batch,state.position.available||1);
      $('depthFloor').value=(state.cfg.exitNet/100).toFixed(2);
    }
    refreshSplit();
  }
  window.scrollTo(0,0);
}
function disconnect(err){
  $('messageStrip').hidden=true;$('velocity').innerHTML='';$('rankNote').textContent='';invalidatePlan();
  $('offline').textContent='连接已断开，原报价不可用。请保持启动窗口运行。'+err.message;
  $('offline').hidden=false;$('conn').className='connect';$('conn').textContent='已断开';
  $('markets').innerHTML='';$('signal').innerHTML='<h2>本机监控未连接</h2>'; $('signal').dataset.code='off';
  $('newTrade').disabled=true;
  $('time').textContent='原报价已失效，请检查本机启动窗口。';
}
async function update(){
  if(checking||saving)return;
  checking=true;
  try{
    const next=await api('state');
    if(!saving && (!state||next.version>=state.version))render(next);
  }catch(e){disconnect(e)}
  finally{checking=false}
}
async function act(route,data={},ok='',dest=''){
  if(!state||saving)return;
  saving=true;
  try{
    const next=await api(route,data);
    document.querySelectorAll('dialog[open]').forEach(x=>x.close());
    render(next);
    if(dest)go(dest);
    if(ok)toast(ok);
  }catch(e){ toast(e.message) }
  finally{saving=false}
}
function stat(t,value,sub,cls=''){
  return `<div class="stat"><span class="muted">${t}</span><b class="${cls}">${value}</b><small>${sub}</small></div>`;
}
function chart(rows){
  const root=$('graph');
  if(rows.length<2){
    root.innerHTML='<div class="empty"><b>'+(state.cfg.source==='manual'?'当前为手动快照':'等待积累有效报价')+'</b><br>仅绘制本机采集的报价，不补造历史记录。</div>';return;
  }
  const start=rows[0][0],end=rows[rows.length-1][0],values=rows.flatMap(v=>[v[1],v[2]]);
  const lo=Math.min(...values)-250,hi=Math.max(...values)+250;
  const x=t=>54+Math.round(480*(t-start)/Math.max(1,end-start));
  const y=v=>151-138*(v-lo)/(hi-lo);
  let content='';
  for(let i=0;i<4;i++){
    const val=lo+(hi-lo)*i/3;
    content+=`<line x1="54" x2="534" y1="${y(val)}" y2="${y(val)}" stroke="#dbe8e6"/><text x="44" y="${y(val)+4}" text-anchor="end">${(val/100).toFixed(1)}</text>`;
    const t=start+(end-start)*i/3;
    content+=`<text x="${x(t)}" y="176" text-anchor="middle">${dtime(t,true).slice(-5)}</text>`;
  }
  for(let k of [2,1]){
    const color=k===1?'#087968':'#cd862a';
    let pts=rows.map((r,i)=>((!i||r[0]-rows[i-1][0]>state.cfg.poll*2.5)?'M':'L')+x(r[0])+' '+y(r[k]).toFixed(2)).join(' ');
    content+=`<path d="${pts}" stroke="${color}" stroke-width="2.2" fill="none" stroke-linejoin="round"/><circle cx="534" cy="${y(rows.at(-1)[k])}" r="4" fill="${color}"/>`;
  }
  root.innerHTML=`<svg viewBox="0 0 564 184" fill="#597075" font-size="12" aria-label="近24小时最高求购和最低在售走势">${content}</svg>`;
}
function render(v){
  if(state&&state.version!==v.version){
    invalidatePlan();
    if(state.cfg.exitNet!==v.cfg.exitNet)$('depthFloor').value=(v.cfg.exitNet/100).toFixed(2);
    if(state.cfg.batch!==v.cfg.batch)$('depthN').value=v.cfg.batch;
  }
  state=v;
  const {cfg:c,position:p,signal:a,platforms:ms,quotes:q}=v,o=p.open;
  const m=a.market, status=a.projections[m], manual=c.source==='manual';
  $('offline').hidden=!v.demo;
  if(v.demo)$('offline').textContent='离线练习 · 不联网采集，不保存账本。关闭程序后清空本次记录。';
  $('newTrade').disabled=false;
  $('conn').textContent=v.src+' · '+(v.polling?'更新中':manual?'未自动采集':v.error?'连接失败':status.issue?'待核实':'采集中');
  $('conn').className='connect'+(!manual&&!status.issue&&!v.error?' ok':'');
  $('welcome').hidden=Object.values(c.fees).every(z=>z.confirmed)&&c.unavailable!=null;
  $('stats').innerHTML=stat('剩余持仓 · 目标 '+c.foundation+' 把',p.qty+'<i>把</i>','目前可售 '+(p.sellable??'待确认')+' 把 · 期初受限 '+p.initialLocked)
    +stat('起始成本 / 把',money(v.cost),'72 把 · 合计 '+money(v.base))
    +stat('净回款减买回支出',money(p.cash),p.netLeft>0?'距期初成本 '+money(p.netLeft):'超出期初成本 '+money(-p.netLeft))
    +stat('减仓部分盈亏',money(p.exitPnl),'减仓 '+p.trim+' 把 · 净均价 '+money(p.exitAvg),p.exitPnl>=0?'oktext':'warn');
  const d=a.advice,rolling=d.kind==='roll', back=a.buying;
  const phase=back?'已卖待处理':rolling?'备用滚仓 · 只复核卖出':'分批退出';
  $('signal').dataset.code=d.kind;
  $('signal').innerHTML=`<div class="sigTag">${phase}　/　${d.market?ms[d.market]:'四平台'}　·　${a.draw?'含提现':'平台余额'}</div>
  <h2>${esc(d.title)}</h2><p>${esc(d.why)} ${esc(d.note)}</p>
  <div class="subgrid"><div><small>${back?'含费买回价 / 把':'本批预计净得 / 把'}</small><span class="value">${money(d.unit)}</span></div>
  <div><small>${back||rolling?'接回标价上限 / 把':'净回款底线 / 把'}</small><span class="value">${money(back||rolling?d.cap:d.facts.bottom)}</span></div></div>
  <div class="buttons"><button class="inline" data-go="${back?'book':'split'}">${back?'处理已卖批次':'核对真实买单'} →</button>
  ${rolling?'<button class="inline" id="soldRoll">已卖出，登记滚仓 →</button>':''}</div>`;
  if(rolling)$('soldRoll').onclick=()=>openTrade('roll');
  showNotes(v.notes);
  $('charttitle').textContent=ms[c.primary]+' · 近 24 小时';
  chart(v.history);
  $('time').textContent=manual?'手动价格不触发通知。':'上次成功 '+dtime(v.lastSuccess)+'　'+(v.polling?'正在请求…':'下次检查 '+dtime(v.next));
  $('refresh').disabled=!!(manual||v.polling||v.time-v.lastPoll<(c.source==='fire'?300:60));
  $('marketnote').textContent=(a.buying?'按含费买回成本升序':'按'+(a.draw?'提现':'余额')+'净求购降序')+' · 每把人民币元。按 '+a.batch+' 把试算，遇总量更少时缩小批量。';
  $('markets').innerHTML=a.ranked.map(k=>{
    const r=q[k]||{},z=a.projections[k],issue=z.issue;
    const stale=!!issue,at=issue||(manual?'手动 · ':'')+dtime(r.at,true);
    return `<tr class="${k===m&&!stale?'mainrow':''}"><td>${ms[k]}<small>${c.fees[k].confirmed?'已核对':'费率待核'} · ${z.sample} 把</small></td>
      <td class="num">${money(r.bid)}</td><td class="num">${money(r.ask)}</td><td class="num ${z.wide?'warn':''}">${money(z.spread)}${z.wide?'<small>价差大</small>':''}</td><td>${r.orders??'—'} / ${r.listed??'—'}</td>
      <td class="num">${stale?'—':money(Math.floor(z.wallet/z.sample))}</td><td class="num">${stale?'—':money(Math.floor(z.draw/z.sample))}</td>
      <td class="num">${money(z.minPrice)} / ${money(z.threshold)}${a.exit?'<small>第二档 '+money(z.second)+'</small>':''}</td>
      <td class="${stale||z.code==='risk'?'warn':'oktext'}">${issue?'已停用':esc(z.label)}<small>${esc(at)}</small></td></tr>`;
  }).join('');
  $('rankNote').textContent='表内是单个平台的报价状态，操作判断见页首。'+(a.exit?'净得首档 '+money(c.exitNet)+' · 第二档 '+money(c.sellNet)+'。':'已有一批卖出，等待处理。');
  $('unlockList').innerHTML=c.initial.map(x=>`<div><b>${x.n} 把 · ${x.until<=v.time?'预计已到':'待解锁'}</b><small>${dtime(x.until,true)}</small></div>`).join('');
  drawTrend(a.trend);
  $('alerts').innerHTML=v.alerts.map(r=>`<div class="infoLine"><time>${dtime(r[0])}</time><b>${esc(r[1])}</b><span>${esc(r[2])}</span></div>`).join('')||'<p class="muted">暂无提醒。达到观察条件才会通知，不会自动挂单。</p>';
  $('bookstats').innerHTML=stat('累计卖出',p.sold+'<i>把</i>','含减仓 '+p.trim+' 把')+stat('累计卖出均价',money(p.avgSold),'扣费前，按成交数量加权')
    +stat('已配对滚仓差额',money(p.delta),'已接 '+p.matched+' 把 · 受限 '+p.locked+' 把')
    +stat('剩余全卖的回本均价',money(a.remainingPrice),ms[m]+' · 按单批'+(a.draw?'提现':'余额')+'估算');
  $('current').innerHTML=o?`<h2>待买回 ${o.left} 把 · ${ms[o.market]}</h2><p>原卖出 ${o.n} 把 × ${money(o.price)}，本批净额 ${money(o.net)}，${o.cashout?'按提现模式':'使用原平台余额'}。</p>
    <p class="muted">按目标差额 ${money(c.minGap)}，每把另留 ${money(c.padding)}。在 ${ms[m]} 买回的上限为 ${money(a.cap)}，最多接回已售数量，报价触及上限仍须复核。</p>
    <div class="buttons"><button class="primary" id="settled">${o.ready?'登记实际买回':'确认到账'}</button><button class="ghost" id="finish">剩余不接，转为减仓</button></div>`:
    '<h2>没有待买回的卖单</h2><p class="muted">卖完为目标，平时选择「减仓卖出」并记录实际净回款。不会提示买回。只有实际选择「滚仓卖出」登记后才跟踪接回价。</p>';
  if(o){
    $('settled').onclick=()=>o.ready?openTrade('buy'):confirm('这笔卖款已到账且确实可以使用？')&&act('trade',{kind:'settle'},'已标记资金可用');
    $('finish').onclick=()=>confirm('将剩余 '+o.left+' 把转为不再接回的减仓记录？')&&act('trade',{kind:'finish'},'已转为减仓。');
  }
  $('undo').disabled=!v.events.length;
  $('trades').innerHTML=v.events.map(e=>`<tr><td>${dtime(e.t)}</td><td>${ms[e.market]}</td><td>${labels[e.kind]}</td><td>${e.n||'—'}</td><td>${e.price?money(e.price):'—'}</td>
     <td>${e.amount?money(e.kind==='buy'?-e.amount:e.amount):'—'}</td><td>${e.amount?(e.custom?'实际':'估算')+(e.kind==='buy'?'支出':e.cashout?'提现':'余额'):'—'}</td></tr>`).join('')||'<tr><td colspan="7" class="empty">尚未登记交易</td></tr>';
  $('locks').innerHTML=p.locks.map(l=>`<p>${l.n} 把 · 预计 ${dtime(l.until)} 后复核</p>`).join('')||'<p class="muted">暂无本机登记的保护期库存</p>';
  if(!init){
    fillSettings();
    $('manualFields').innerHTML=Object.entries(ms).map(([k,t])=>`<div class="fields"><label>${t} · 求购<input type="number" min=".01" step=".01" id="${k}bid"></label><label>最低在售<input type="number" step=".01" min=".01" id="${k}ask"></label></div>`).join('');
    $('depthFields').innerHTML=Object.entries(ms).map(([k,name])=>`<div><label>${name}<textarea rows="3" id="depth_${k}" placeholder="每行一个档位"></textarea></label><small id="depthprice_${k}"></small></div>`).join('');
    $('depthFloor').value=(c.exitNet/100).toFixed(2);
    $('depthN').value=c.batch;
    init=true;
  }
  if(tab==='calc'){calc();membership()}
  if(tab==='split')refreshSplit();
}
const numeric=['ttl','poll','foundation','batch','limit'], yuan=['exitNet','sellNet','minGap','padding','danger'];
const fpKeys=['sell','buy','withdraw','minimum','extra','round','confirmed'];
function switchSource(){
  const fire=$('source').value==='fire';
  $('csBox').hidden=$('source').value!=='cs';
  for(let option of $('poll').options)option.disabled=fire&&Number(option.value)<300;
  if(fire&&Number($('poll').value)<300)$('poll').value='300';
}
function fillSettings(){
  const c=state.cfg;
  editing=state.version;
  for(let key of [...numeric,'primary','source'])$(key).value=c[key];
  for(let key of yuan)$(key).value=(c[key]/100).toFixed(2);
  $('popup').checked=c.popup;
  $('initialFields').innerHTML=c.initial.map((x,i)=>`<div><label>第 ${i+1} 批 · 把数<input required id="startN${i}" type="number" min="0" max="72" value="${x.n}"></label>
  <label>预计到期<input required id="startT${i}" type="datetime-local" value="${localTime(x.until)}"></label></div>`).join('');
  $('cashout').value=String(Number(c.cashout));
  $('unavailable').value=c.unavailable??'';
  $('feeFields').innerHTML=Object.entries(state.platforms).map(([k,t])=>`<tr><td>${t}</td>`+fpKeys.map((r,i)=>{
    const id='fee_'+k+'_'+r;
    return '<td>'+(i>4?`<input aria-label="${t} ${r}" type="checkbox" id="${id}" ${c.fees[k][r]?'checked':''}>`:
        `<input aria-label="${t} ${r}" type="number" step=".01" min="0" max="${r==='minimum'?1000:30}" required id="${id}" value="${c.fees[k][r]/100}">`)+'</td>';
  }).join('')+'</tr>').join('');
  $('token').value='';$('bark').value='';$('stopPush').checked=false;$('forget').checked=false;
  $('token').placeholder=state.hasToken?'本次运行已有令牌，留空保留':'仅在本机输入行情令牌';
  $('bark').placeholder=state.hasBark?'已启用，留空保留':'可选。只输入 Key';
  switchSource();
}
$('settingsForm').onsubmit=e=>{
  e.preventDefault();
  const c=structuredClone(state.cfg);
  for(let key of numeric)c[key]=Number($(key).value);
  for(let key of yuan)c[key]=dbl($(key).value);
  c.primary=$('primary').value; c.source=$('source').value;
  c.cashout=$('cashout').value==='1';
  c.unavailable=$('unavailable').value===''?null:Number($('unavailable').value);
  c.popup=$('popup').checked;
  c.rollMode=false;
  c.initial=c.initial.map((x,i)=>({n:Number($('startN'+i).value),until:Math.floor(new Date($('startT'+i).value).getTime()/1000)}));
  for(let k of Object.keys(c.fees))fpKeys.forEach((r,i)=>{
    const el=$('fee_'+k+'_'+r);
    c.fees[k][r]=i>4?el.checked:dbl(el.value);
  });
  act('settings',{cfg:c,token:$('token').value,bark:$('bark').value,forget:$('forget').checked,
      stopPush:$('stopPush').checked,version:editing},'已保存设置，观察条件将在新报价到达时复核。','main').then(()=>{
        $('token').value='';$('bark').value='';
  });
};
$('source').onchange=switchSource;
function calc(){
  if(!state)return;
  const c=state.cfg, n=Number($('simN').value), sell=dbl($('simSell').value), buy=dbl($('simBuy').value);
  if(!n||!sell||!buy||!$('calcForm').checkValidity()){
      $('simRows').innerHTML='';$('simMode').textContent='请填写有效数量和价格。';return;
  }
  $('simRows').innerHTML=Object.entries(state.platforms).map(([k,name])=>{
    const f=c.fees[k], res=tx(sell,n,f,c.cashout), out=n*(buy+fee(buy,f.buy)),gap=res.net-out;
    return `<tr><td>${name}${f.confirmed?'':'<small>费率待核</small>'}</td><td>${money(res.service)}</td><td>${money(res.wallet)}</td><td>${money(res.after)}</td>
      <td>${money(out)}</td><td>${money(gap)}</td><td class="${gap>=n*c.padding?'oktext':'warn'}">${money(gap-n*c.padding)}</td></tr>`;
  }).join('');
  $('simMode').textContent=(c.cashout?'按提现后到账':'按平台余额')+'计算本轮差额。每把缓冲 '+money(c.padding)+' 只用于留余量，实际账本不会重复扣除。';
}
let tradeVersion=0;
function openTrade(k){
  if(!state)return;
  tradeVersion=state.version;
  $('tradeForm').reset();
  $('tradeDialog').querySelector('.formError')?.remove();
  const o=state.position.open;
  $('rollOption').disabled=!!o;
  $('kind').value=k||'trim';
  $('proceeds').value=String(Number(state.cfg.cashout));
  $('num').value=Math.min(state.cfg.batch,$('kind').value==='buy'?o?.left||state.cfg.batch:state.position.available||1);
  $('market').value=state.signal.market;
  if(k==='roll'&&state.signal.advice.kind==='roll')$('num').value=state.signal.advice.n;
  $('tradeDialog').showModal();preview();
}
function preview(){
  if(!state)return;
  const k=$('kind').value,b=k==='buy',p=state.position,o=p.open,c=state.cfg;
  const draw=String($('proceeds').value)==='1';
  $('proceedsBox').hidden=b;
  $('readyBox').hidden=k!=='roll';
  $('actualLabel').textContent=b?'实际含费支出总额（元，可选）':draw?'实际提现到账总额（元，可选）':'实际平台净到账总额（元，可选）';
  $('market').disabled=!!(b&&o&&!o.cashout);
  if($('market').disabled)$('market').value=o.market;
  let txt=b?'本批可买回 '+(o?.ready?o.left:0)+' 把。只在真实买回后记录。':k==='trim'?'永久减仓，未占用底仓的可售数量 '+p.available+' 把。':'本批可登记滚仓卖出 '+p.canRoll+' 把。建议先小批核价。';
  const price=dbl($('price').value),n=Number($('num').value),f=c.fees[$('market').value];
  if(price&&n&&price>0&&n>0){
    const val=b?n*(price+fee(price,f.buy)):tx(price,n,f,draw).net;
    txt+=' 估算'+(b?'支出':'净到账')+' '+money(val)+'。';
    const actual=$('actual').value?dbl($('actual').value):val;
    if(b&&o){
      const gap=Math.floor(o.net*n/o.n)-actual;
      txt+=' 本批差额约 '+money(gap)+'。';
      if(gap<n*(c.minGap+c.padding))txt+=' 低于预设目标，只在确实成交后登记。';
    }
    if(!b&&actual<n*state.cost)txt+=' 注意，净得低于每把 368 元。';
  }
  $('tradePreview').textContent=txt;
}
$('tradeForm').oninput=preview;
$('tradeForm').onsubmit=e=>{
  e.preventDefault();
  const data={kind:$('kind').value,explicitRoll:$('kind').value==='roll',price:$('price').value,n:Number($('num').value),market:$('market').value,actual:$('actual').value,
              ready:$('ready').checked,cashout:String($('proceeds').value)==='1',version:tradeVersion};
  act('trade',data,'已写入本地账本，没有向平台下单。','book');
};
$('manualForm').onsubmit=e=>{
  e.preventDefault();
  let values={};
  for(let k of Object.keys(state.platforms))values[k]={bid:$(k+'bid').value,ask:$(k+'ask').value};
  act('manual',{text:$('fpText').value,values},'手动快照已更新。','main');
};
$('manualBtn').onclick=()=>{
  if(state.cfg.source!=='manual'){
    go('config');$('source').value='manual';switchSource();toast('请保存「手动快照」设置，再点行情页的手动快照按钮。');return;
  }
  $('manualDialog').querySelector('.formError')?.remove();$('manualForm').reset();$('manualDialog').showModal();
};
$('newTrade').onclick=()=>openTrade();
$('test').onclick=()=>act('test',{},'已触发本机测试，请检查提醒记录和接收端。');
$('undo').onclick=()=>{const e=state.events[0]; if(e&&confirm('撤销最后一条「'+labels[e.kind]+'」本机记录？平台订单不受影响。'))act('undo',{id:e.id},'末笔记录已撤销')};
$('calcForm').onsubmit=e=>e.preventDefault();
$('calcForm').oninput=calc;
$('copyBid').onclick=()=>{
  const m=state.signal.market;
  if(state.signal.projections[m].issue)return toast('没有可用求购报价');
  $('simSell').value=state.quotes[m].bid/100;calc();
};
$('refresh').onclick=()=>act('refresh',{},'已请求刷新。');
async function download(name){
  try{
    const blob=await api(name,null,true), a=document.createElement('a');
    a.href=URL.createObjectURL(blob);a.download='JadeWatch-'+name+'.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000);
  }catch(e){toast(e.message)}
}
$('export').onclick=()=>download('trades');
$('quotesCSV').onclick=()=>download('prices');
document.addEventListener('click',e=>{
  let btn=e.target.closest('[data-go]');
  if(btn)go(btn.dataset.go);
  if(e.target.matches('.close'))e.target.closest('dialog').close();
});

function localTime(t){
  const d=new Date(t*1000);
  return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16);
}
function drawTrend(z){
  const facts=state.signal.advice.facts;
  const evidence=Object.entries(facts.detail).map(([k,r])=>{
    let text=r.n<2?'待更新':r.up?'已回升':r.declines===0?'未连跌':r.declines+' 次下移 / '+r.minutes+' 分钟 / −'+(r.drop/100).toFixed(2)+'%';
    return `<span class="${r.down?'warn':r.up?'oktext':''}">${state.platforms[k]}　${text}</span>`;
  }).join('');
  const movement=r=>r.median==null?'积累中':(r.median>0?'+':'')+(r.median/100).toFixed(2)+'% · '+Object.keys(r.byMarket).length+' 家';
  const summary=z.stress?'多平台求购急跌，暂停接回':z.fast.median==null||z.deep.median==null?'等足够的同平台样本':'未同时达到两项急跌条件';
  const bp=x=>x==null?'—':(x>0?'+':'')+(x/100).toFixed(2)+'%';
  const detail=Object.entries(state.platforms).filter(([k])=>z.fast.byMarket[k]!=null||z.deep.byMarket[k]!=null)
        .map(([k,name])=>name+'　'+bp(z.fast.byMarket[k])+' / '+bp(z.deep.byMarket[k])).join('　 ·　 ');
  const vol=z.volume==null?'暂无':z.volume+' 把';
  const ratio=z.prior>0&&z.volume!=null?'，对前一日同期 '+((z.volume/z.prior-1)*100).toFixed(1)+'%':'，暂无可比前值';
  $('velocity').className='pulse'+(z.stress?' alarm':'');
  $('velocity').innerHTML=`<div class="read"><b>持续走弱 ${facts.down.length} / ${facts.valid} 家</b>${evidence}</div>
  <p class="tiny">至少两家且过半 · 15 至 45 分钟内连续下调至少 3 次 · 合计跌幅至少 1% · 最新在售未回升。依据新报价判断，不按刷新次数计数。</p>
  <div class="read extra"><b class="${z.stress?'warn':'oktext'}">${summary}</b>
    <span>30 分钟　<b>${movement(z.fast)}</b></span><span>2 小时　<b>${movement(z.deep)}</b></span>
    <span>24 小时参考成交　<b>${vol}</b>${z.volume!=null?ratio:''}</span></div>
    ${detail?'<p class="tiny">30 分钟 / 2 小时　'+detail+'</p>':''}
    <p class="tiny">按同平台最高求购变化的中位数计算。30 分钟跌至少 3%、2 小时跌至少 6%，且各时段均至少两家达到相应跌幅时提示复核。24 小时参考成交无法单独确认短时放量。提醒不会启动滚仓。</p>`;
}
function membership(){
  if(!state)return;
  const form=$('memberForm'),p=dbl($('memberPrice').value),n=Number($('memberN').value),before=dbl($('regularRate').value),
        after=dbl($('memberRate').value),has=$('dues').value!=='',cost=dbl($('dues').value),el=$('memberAnswer');
  if(!form.checkValidity()||!p||!n){el.textContent='请核对输入范围。';return}
  const unit=fee(p,before)-fee(p,after),gross=unit*n;
  if(unit<=0){el.textContent='按这组费率没有交易费节省。';return}
  el.innerHTML=`<b>${state.platforms[$('memberMarket').value]} · 每把省 ${money(unit)}，共省 ${money(gross)}</b>`+
    (has?`按未退会费计算，净差额 ${money(gross-cost)}，至少卖 ${Math.ceil(cost/unit)} 把才抵回会费。`:
      `如果实付会费达到 ${money(gross)}，这批交易就没有额外节省。`);
}
$('memberMarket').onchange=()=>{
  const k=$('memberMarket').value;
  $('regularRate').value=state.cfg.fees[k].sell/100;
  $('memberRate').value=k==='c5'?0.5:0;
  $('dues').value='';
  membership();
};
$('memberForm').oninput=membership;
$('memberForm').onsubmit=e=>e.preventDefault();
let planExpiry=0,planRevision=0,levelsSince=0;
function invalidatePlan(){
  planExpiry=0;
  planRevision++;
  $('planResult').textContent='请核对当前求购档位。填入已确认的价格和数量后再计算。';
}
function refreshSplit(){
  const s=state.position;
  for(const k of Object.keys(state.platforms)){
    const q=state.quotes[k],v=state.signal.projections[k];
    $('depthprice_'+k).textContent=v.issue||('参考求购 '+money(q.bid)+' · '+dtime(q.at,true));
  }
  $('splitNote').textContent='当前可分配 '+(s.sellable===null?'待核实':s.available+' 把')+'。例如 390 2 代表 390 元能接两把。同一买单不要重复录入。';
  if(levelsSince&&Date.now()-levelsSince>=300000){clearLevels();$('planResult').textContent='录入的买单已超过 5 分钟，请重新核实后填入。'}
  else if(planExpiry&&Date.now()>=planExpiry)invalidatePlan();
}
function clearLevels(){
  if(state)for(const k of Object.keys(state.platforms))$('depth_'+k).value='';
  levelsSince=0;invalidatePlan();
}
$('clearSplit').onclick=clearLevels;
$('splitForm').oninput=e=>{
  if(e.target.id.startsWith('depth_')&&!levelsSince)levelsSince=Date.now();
  invalidatePlan();
};
$('splitForm').onsubmit=async e=>{
  e.preventDefault();refreshSplit();
  const levels={};
  for(let k of Object.keys(state.platforms))levels[k]=$('depth_'+k).value;
  const revision=++planRevision;
  try{
    const result=await api('split',{levels,n:Number($('depthN').value),floor:dbl($('depthFloor').value)});
    if(revision!==planRevision)return;
    function card(title,r){
      let parts=r.parts.map(x=>`<p><strong>${state.platforms[x.market]}${x.confirmed?'':'（费率待核）'}</strong>　${x.levels.map(([p,n])=>money(p)+' × '+n).join('，')}，净得 ${money(x.net)}</p>`).join('');
      return `<div><h3>${title} · 可分 ${r.qty} / ${result.n} 把</h3>
        <b>净回款 ${money(r.net)}</b>${parts}
        <p>对比每把 368 元，差额 ${money(r.diff)}</p>
        ${r.missing?'<span class="warn">还有 '+r.missing+' 把没有符合下限的买单，未强行分配。</span>':''}</div>`;
    }
    if(!levelsSince)levelsSince=Date.now();
    planExpiry=levelsSince+300000;
    $('planResult').innerHTML='<div class="plans">'+card('分别留余额',result.wallet)+card('分别提现',result.payout)+'</div>本机试算 '+dtime(result.time)+' · 两套方案二选一。成交前重新确认买单和手续费。';
  }catch(e){invalidatePlan();$('planResult').textContent=e.message}
};

function showNotes(notes){
  const active=notes.filter(n=>n.status!=='expired');
  const top=active.find(n=>n.status==='conflict')||active[0];
  $('messageStrip').hidden=!top;
  if(top){
    const mixed=active.some(n=>n.side==='偏多')&&active.some(n=>n.side==='偏空');
    $('messageStrip').innerHTML=`<div><b>消息对照　·　${esc(top.side)}　${esc(top.label)}</b><br>
      <small>${active.length} 条有效消息　${mixed?'消息方向有分歧。':''}消息不改变净回款底线或行动规则。</small></div><button data-go="intel" class="secondary">查看对照</button>`;
  }
  $('notes').innerHTML=notes.map(n=>{
    const moves=Object.entries(n.delta).map(([k,z])=>state.platforms[k]+' '+(z>0?'+':'')+(z/100).toFixed(2)+'%').join('　');
    return `<div class="quoteNote"><div class="between"><b>${esc(n.side)} · ${esc(n.label)}</b>${n.status==='expired'?'':'<button class="link" data-expire="'+n.id+'">结束跟踪</button>'}</div>
          <div class="tiny">${dtime(n.t)} 至 ${dtime(n.end)} · 本机时间</div>
          <p>${esc(n.memo)}</p><div class="${n.status==='conflict'?'warn':'muted'}">${moves}</div></div>`;
  }).join('')||'<p class="muted">还没有消息。建议等自动行情更新后再记录，便于对比之后的变化。</p>';
}
$('noteText').oninput=()=>{
  const parts=$('noteText').value.trim().split(/\s*[|｜]\s*/);
  if(parts.length>2&&['偏多','偏空','待核'].includes(parts[0])&&/^\d{1,4}$/.test(parts[1])){
    $('noteSide').value=parts[0];$('noteTTL').value=parts[1];
  }
};
$('noteForm').onsubmit=async e=>{
  e.preventDefault();
  if(saving)return;
  const old=state.version;
  await act('note',{text:$('noteText').value,direction:$('noteSide').value,ttl:Number($('noteTTL').value)},'已在本机记录。');
  if(state.version>old)$('noteForm').reset();
};
$('notes').onclick=e=>{
  const id=e.target.dataset?.expire;
  if(id)act('expire',{id:Number(id)},'已结束跟踪。');
};
function summaryText(v){
  const a=v.signal,p=v.position,c=v.cfg,d=a.advice;
  const lines=['璞玉 · '+v.src+' · '+new Date(v.time*1000).toISOString()+'（UTC）',
    '持仓 '+p.qty+' 把，可售 '+(p.sellable??'待核')+' 把，成本 '+money(v.cost)+'，净回款减买回 '+money(p.cash),
    '净回款底线 '+money(d.facts.bottom)+'，首档 '+money(c.exitNet)+'，第二档 '+money(c.sellNet)+'。'+(a.draw?'含提现':'留余额'),
    '软件判断　'+d.title+'。'+d.why+' '+d.note];
  if(p.open)lines.push('待接 '+p.open.left+' 把，卖出净额 '+money(p.open.net)+'，原数量 '+p.open.n+'，可用 '+(p.open.ready?'是':'否')+'，上限 '+money(d.cap));
  for(const [k,t] of Object.entries(v.platforms)){
    const q=v.quotes[k],r=a.projections[k],f=c.fees[k],b=d.facts.detail[k];
    lines.push(t+'　'+(r.issue||('求购 '+money(q.bid)+' / 在售 '+money(q.ask)+'，求购总数 '+(q.orders??'未知')+'，'+r.sample+' 把试算每把净得 '+money(r.bidNet)+'，约 '+Math.max(0,Math.round((v.time-q.at)/60))+' 分钟前更新'))+
      '，卖费 '+f.sell/100+'%，提现 '+f.withdraw/100+'%'+(f.confirmed?' 已核':' 待核')+
      (b?'，连续下移 '+b.declines+' 次 / '+b.minutes+' 分钟 / '+(b.drop/100).toFixed(2)+'%':''));
  }
  const m=x=>x==null?'不足':(x/100).toFixed(2)+'%';
  lines.push('求购变化中位数　30 分钟 '+m(a.trend.fast.median)+'，2 小时 '+m(a.trend.deep.median)+'。24 小时参考成交 '+(a.trend.volume??'未知')+'，前值 '+(a.trend.prior??'未知'));
  return lines.join('\n');
}
$('copyReview').onclick=async()=>{
  if(!state)return;
  try{
    const v=await api('state');
    $('reviewText').value=summaryText(v);
    $('clipHint').textContent='请先核对时间和金额。';
    $('copyDialog').showModal();
  }catch(e){toast('监控未连接，已停止复制旧报价。')}
};
$('writeClip').onclick=async()=>{
  try{
    await navigator.clipboard.writeText($('reviewText').value);
    $('clipHint').textContent='已复制，可粘贴到聊天。';
  }catch(e){
    $('reviewText').focus();$('reviewText').select();$('clipHint').textContent='文字已选中，请按 Ctrl+C 复制。';
  }
};
update();
setInterval(update,6000);
