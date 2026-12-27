'use strict';
const $ = id => document.getElementById(id);
const path = '/api/matches/demo/';
let balls = [], cursor = 0, socket, delay = 500, live = false, retry, toastTimer;
let account = null, signup = false, picks = [], chats = new Map(), mode = 'rules';
function node(tag, text, cls='') {
  const el = document.createElement(tag);
  el.textContent = text;
  el.className = cls;
  return el;
}
function toast(text) {
  clearTimeout(toastTimer);
  $('toast').hidden=false;
  $('toast').textContent=text;
  toastTimer=setTimeout(()=>$('toast').hidden=true,3800);
}
async function api(url, body, headers={}) {
  const r = await fetch(url, {
    method:body?'POST':'GET',cache:'no-store',signal:AbortSignal.timeout(25000),
    headers:{'Content-Type':'application/json',...headers,
      ...(account?{Authorization:'Bearer '+account.token}:{})},
    body:body?JSON.stringify(body):undefined
  });
  const data = await r.json();
  if (r.status===401 && account) reset();
  if (!r.ok) throw new Error(typeof data.detail==='string'?data.detail:'Check the input and try again.');
  return data;
}
function chip(code) {
  const cls = {'4':'four','6':'six','W':'out','Wd':'extra','Nb':'extra'}[code]||'';
  return node('span',code==='0'?'•':code,'chip '+cls);
}
function score() {
  if (!balls.length) return;
  const b=balls[0];
  $('game').textContent='GAME '+b.cycle+'   /   INNINGS '+b.innings+' OF 2';
  $('teams').textContent=b.team+' vs '+(b.innings===1?'Bengaluru':'Mumbai');
  $('score').textContent=b.totalRuns+'/'+b.wickets;
  $('overs').textContent=b.overs+' / 5 ov';
  $('rate').textContent='CRR '+b.runRate.toFixed(2);
  $('chase').textContent=b.result || (b.innings===1?
    (b.inningsEnded?'Innings complete · Target '+(b.totalRuns+1):'Batting first · '+(30-b.legalBalls)+' balls left'):
    'Need '+(b.first+1-b.totalRuns)+' from '+(30-b.legalBalls)+' balls · Target '+(b.first+1));
  const over=balls.filter(x=>x.cycle===b.cycle && x.innings===b.innings && x.over===b.over).reverse();
  $('striptitle').textContent='Over '+b.over;
  $('chips').replaceChildren(...over.map(x=>chip(x.code)));
  $('delivery').replaceChildren(...balls.map(x=>{
    const row=node('div','','row');
    const text=node('div','');
    text.append(node('strong',x.bowler+' to '+x.batter),node('p',x.commentary));
    const tm=node('time','#'+x.seq);
    tm.title=x.source==='ai'?'AI commentary':'Recorded outcome';
    row.append(node('small',x.overs),chip(x.code),text,tm);
    return row;
  }));
  pickView();
  try {localStorage.setItem('krik-score',JSON.stringify({balls,mode}));} catch {}
}
const same = (a,b)=>a.cycle===b.cycle && a.innings===b.innings && a.over===b.over;
function pickView() {
  const t=balls[0]?.nextPrediction;
  if(!t) return;
  const chosen=picks.find(x=>same(x,t));
  const done=picks.find(x=>x.points!==null);
  $('question').textContent='Innings '+t.innings+' · Over '+t.over+' runs?';
  document.querySelectorAll('[data-pick]').forEach(btn=>{
    btn.disabled=!!chosen||!live;
    btn.classList.toggle('selected',chosen?.bucket===btn.dataset.pick);
  });
  $('picknote').textContent=(chosen?'Pick saved · '+chosen.bucket:'Exact +10 pts · Adjacent +3 pts')+
    (done?' · Last '+(done.points<0?'void':'+'+done.points):'');
}
function ranks(rows) {
  $('board').replaceChildren(...rows.map((p,i)=>{
    const li=node('li','');
    li.append(node('small',String(i+1).padStart(2,'0')),node('span',p.name),node('b',p.points+' pts'));
    return li;
  }));
  if(!rows.length) $('board').append(node('p','The first scored prediction earns a place here.'));
}
function messages(rows) {
  rows.forEach(m=>chats.set(m.id,m));
  const data=[...chats.values()].sort((a,b)=>a.id-b.id).slice(-50);
  chats=new Map(data.map(x=>[x.id,x]));
  const box=$('messages');
  box.replaceChildren(...data.map(m=>{
    const p=node('p','');
    p.append(node('b',m.name+'  '),document.createTextNode(m.text));
    return p;
  }));
  if(!data.length) box.append(node('p','No messages yet. Start the conversation.'));
  box.scrollTop=box.scrollHeight;
}
async function mine(){
  if(!account) return;
  try {picks=(await api(path+'mine')).picks;pickView();}catch(e){toast(e.message);}
}
function status(on){
  live=on;
  $('status').className=on?'live':'';
  $('status').textContent=on?'Live':(!navigator.onLine?'Offline':'Connecting…')+
    (balls.length?' · '+new Date(balls[0].recordedAtMs).toLocaleTimeString('en-GB'):'');
  for(const id of ['talk','query']) $(id).querySelector('button').disabled=!on;
  pickView();
}
async function connect() {
  clearTimeout(retry);
  status(false);
  if(!balls.length){
    try {
      const m=(await api('/api/matches')).matches[0];
      balls=m.recent;cursor=m.lastSeq;mode=m.ai;score();
    } catch {
      $('delivery').textContent='Unable to load the match. Retrying…';
      retry=setTimeout(connect,2500);return;
    }
  }
  if(socket && socket.readyState<2) return;
  const ws=socket=new WebSocket((location.protocol==='https:'?'wss://':'ws://')+location.host+'/ws?matchId=demo&since='+cursor);
  ws.onopen=async()=>{
    if(socket!==ws)return;
    delay=500;
    try{
      const [m,h,l]=await Promise.all([api('/api/matches'),api(path+'chat'),api(path+'leaderboard')]);
      if(socket!==ws||ws.readyState!==1)return;
      const snap=m.matches[0];
      mode=snap.ai;
      if(cursor>snap.lastSeq && !snap.recent.some(b=>balls.some(y=>y.seq===b.seq && y.recordedAtMs===b.recordedAtMs))){
        balls=snap.recent;cursor=snap.lastSeq;ws.close();return;
      }
      for(const x of snap.recent){
        const row=balls.find(y=>y.seq===x.seq);
        if(row && x.source==='ai')Object.assign(row,x);
      }
      $('mod').textContent='Public chat · '+(mode==='rules'?'Rules only':'AI moderation enabled');
      messages(h.messages);ranks(l.leaderboard);mine();score();
      status(true);
    }catch{ws.close();}
  };
  ws.onmessage=({data})=>{
    if(ws!==socket)return;
    const x=JSON.parse(data);
    if(x.type==='ball'){
      if(x.seq<=cursor)return;
      if(x.seq!==cursor+1){ws.close();return;}
      cursor=x.seq;
      balls=[x,...balls.slice(0,31)];
      score();
      if(x.overEnded)mine();
    } else if(x.type==='commentary'){
      const row=balls.find(y=>y.seq===x.ballSeq);
      if(row){row.source='ai';row.commentary=x.text;score();}
    } else if(x.type==='leaderboard')ranks(x.leaderboard);
    else if(x.type==='chat') messages([x]);
  };
  ws.onclose=async()=>{
    if(socket!==ws)return;
    status(false);
    if(navigator.onLine){
      try{
        const snap=(await api('/api/matches')).matches[0];
        if(snap.lastSeq<cursor){balls=snap.recent;cursor=snap.lastSeq;score();}
      }catch{}
    }
    if(socket!==ws)return;
    retry=setTimeout(connect,delay+Math.random()*250);
    delay=Math.min(8000,delay*2);
  };
}
function authMode(create){
  signup=create;
  $('display').hidden=!create;
  $('identity').elements.name.required=create;
  $('welcome').textContent=$('submit').textContent=create?'Create account':'Sign in';
  $('switch').textContent=create?'Already registered? Sign in':'Create a free account';
  $('autherror').textContent='';
}
function signed(){
  if(account)return true;
  authMode(false);
  $('auth').showModal();
  return false;
}
function reset(){
  account=null;picks=[];$('account').textContent='Sign in';pickView();
}
$('account').onclick=async()=>{
  if(!signed())return;
  try{await api('/api/auth/logout',{});}catch{}
  reset();toast('Signed out');
};
$('close').onclick=()=>$('auth').close();
$('switch').onclick=()=>authMode(!signup);
$('identity').onsubmit=async e=>{
  e.preventDefault();
  $('submit').disabled=true;
  try{
    account=await api('/api/auth/'+(signup?'signup':'login'),Object.fromEntries(new FormData(e.target)));
    $('account').textContent=account.user.name.slice(0,10)+' · Sign out';
    $('auth').close();e.target.reset();mine();toast('Signed in. You can now participate.');
  }catch(e){$('autherror').textContent=e.message;}
  finally{$('submit').disabled=false;}
};
document.querySelectorAll('[data-view]').forEach(btn=>btn.onclick=()=>{
  document.querySelectorAll('[data-view]').forEach(b=>{
    b.setAttribute('aria-pressed',String(b===btn));$(b.dataset.view).hidden=b!==btn;
  });
  if(btn.dataset.view==='chat')$('messages').scrollTop=$('messages').scrollHeight;
});
document.querySelectorAll('[data-pick]').forEach(btn=>btn.onclick=async()=>{
  if(!signed()||!live)return;
  const {cycle,innings,over}=balls[0].nextPrediction;
  try{
    const saved=await api(path+'predictions',{innings,over,bucket:btn.dataset.pick},{'X-Cycle':String(cycle)});
    picks.unshift(saved);pickView();mine();
  }catch(e){toast(e.message);mine();}
});
for(const id of ['talk','query']){
  $(id).onsubmit=async e=>{
    e.preventDefault();
    if(!signed()||!live)return;
    const input=$(id).querySelector('input'), text=input.value.trim();
    if(!text||input.readOnly)return;
    input.readOnly=true;
    try{
      if(id==='talk'){
        messages([await api(path+'chat',{text})]);
      } else {
        $('answer').textContent='Checking the scorecard…';
        $('answer').textContent=(await api(path+'ask',{question:text})).answer;
      }
      input.value='';
    }catch(e){if(id==='query')$('answer').textContent=e.message;else toast(e.message);}
    finally{input.readOnly=false;}
  };
}
$('suggest').querySelectorAll('button').forEach(btn=>btn.onclick=()=>{
  $('query').querySelector('input').value=btn.textContent;
  $('query').requestSubmit();
});
try{
  const cache=JSON.parse(localStorage.getItem('krik-score'));
  if(cache?.balls?.length){balls=cache.balls;cursor=balls[0].seq;mode=cache.mode;score();}
}catch{}
window.addEventListener('offline',()=>{socket?.close();status(false);});
window.addEventListener('online',()=>{if(!socket||socket.readyState>=2)connect();});
if('serviceWorker' in navigator)navigator.serviceWorker.register('/sw.js').catch(()=>{});
connect();
