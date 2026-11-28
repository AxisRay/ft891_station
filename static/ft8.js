'use strict';
(function(){
  const $=id=>document.getElementById(id);
  const now=()=>window.RadioServerClock?.now()??Date.now();
  const messageTokens=message=>String(message||'').toUpperCase().replace(/[<>]/g,'').trim().split(/\s+/);
  let active=false,poll=null,client='',sender=null,config={callsign:'',grid:''},rows=[],lastQsoId=null,transmitReady=false,transmitAvailable=false,enableTransmit=null,disableTransmit=null,transmitBusy=false,transmitting=false,automatic=null,autoSending=false;
  const answeredCqs=new Set(),handledMessages=new Set();
  let renderedSignature='';
  let sequenceSession=null;
  let autoArmed=false,autoTimer=null,sessionCounter=0,progressTimer=null,receiving=false,lastAudioAt=-Infinity,receiveError='';
  // Advance stale records directly to the next slot with the same TX parity.
  const futureSlot=(slot,minimum)=>slot+Math.max(0,Math.ceil((minimum-slot*15000)/30000))*2;
  const rowKey=row=>`${row.direction||'RX'}|${row.slot??row.utc??''}|${row.raw||row.message||''}`;
  function callsignFromCQ(message){
    const tokens=messageTokens(message);
    if(tokens[0]!=='CQ')return '';
    return tokens.slice(1).find(token=>token.length>=3&&token.length<=16&&/^[A-Z0-9/]+$/.test(token)&&/[A-Z]/.test(token)&&/[0-9]/.test(token))||'';
  }
  function contactFromRow(row){
    const tokens=messageTokens(row.message);
    const peer=callsignFromCQ(row.message)||row.country_callsign||tokens[row.direction==='TX'?0:1]||'';
    return peer!==config.callsign.toUpperCase()&&/^[A-Z0-9/]{3,16}$/.test(peer)&&/[A-Z]/.test(peer)&&/[0-9]/.test(peer)?peer:'';
  }
  function markCQAnswered(peer,key){
    if(key)answeredCqs.add(key);
    for(const row of rows)if(callsignFromCQ(row.message)===peer)answeredCqs.add(rowKey(row));
  }
  function markObservedAnswers(){
    const pending=new Map();
    for(const row of rows){
      const caller=callsignFromCQ(row.message);
      if(caller){if(!pending.has(caller))pending.set(caller,[]);pending.get(caller).push(rowKey(row));continue;}
      const tokens=messageTokens(row.message);
      if(tokens.length<3||tokens[0]===tokens[1]||!/[A-Z]/.test(tokens[1])||!/[0-9]/.test(tokens[1]))continue;
      if(!/^(?:[A-R]{2}[0-9]{2}|R?[+-][0-9]{1,2}|RRR|RR73|73)$/.test(tokens[2]))continue;
      for(const key of pending.get(tokens[0])||[])answeredCqs.add(key);
    }
  }
  function render(){
    const signature=JSON.stringify([rows,config,transmitReady,transmitBusy,[...answeredCqs]]);
    if(signature===renderedSignature)return;
    renderedSignature=signature;
    for(const [id,related] of [['ft8All',false],['ft8QsoTraffic',true]]){
      const container=$(id),bottom=container.scrollHeight-container.scrollTop-container.clientHeight<40,position=container.scrollTop;
      const table=document.createElement('table');table.className='ft8-table';
      const head=table.createTHead().insertRow();
      for(const label of ['UTC','收发','SNR · dB','DT · s','频率 · Hz','国家','报文']){const th=document.createElement('th');th.scope='col';th.textContent=label;head.append(th);}
      const body=table.createTBody();
      for(const row of rows.slice(-120)){
        const message=String(row.message||''),tx=row.direction==='TX';
        if(related?!(tx||(config.callsign&&messageTokens(message).includes(config.callsign.toUpperCase()))):tx)continue;
        const peer=tx?'':callsignFromCQ(message),key=rowKey(row),entry=body.insertRow();entry.className='ft8-entry';
        if(peer)entry.classList.add(answeredCqs.has(key)?'ft8-cq-answered':'ft8-cq-unanswered');
        if(related&&!tx)entry.classList.add('ft8-qso-rx');
        const values=[row.utc||'--:--:--',tx?'TX':'RX',row.snr==null?'—':String(row.snr),row.dt==null?'—':Number(row.dt).toFixed(2),row.audio_frequency==null?'—':Math.round(row.audio_frequency),row.country||'—',message];
        for(const [index,value] of values.entries()){const cell=entry.insertCell();cell.textContent=value;cell.title=String(value);if(index===5){cell.className='ft8-country';cell.title=row.country?`${row.country} · 按呼号 ${row.country_callsign||''} 前缀识别`:'未识别国家';}if(index===6)cell.className='ft8-message';}
        const contact=tx?'':contactFromRow(row);if(contact){entry.dataset.contactPeer=contact;entry.dataset.recordKey=key;entry.classList.add('ft8-contact-record');entry.title='双击选择目标并生成通联序列';}
        if(peer){entry.dataset.cqKey=key;entry.dataset.peer=peer;entry.title=answeredCqs.has(key)?'已应答':'双击选择目标并生成通联序列';entry.classList.add('ft8-cq-record');}
      }
      if(!body.rows.length){const cell=body.insertRow().insertCell();cell.colSpan=7;cell.textContent=related?'暂无与本机呼号相关的收发':'等待完整 FT8 时隙…';}
      container.replaceChildren(table);container.scrollTop=bottom?container.scrollHeight:position;
    }
  }
  async function readState(){
    try{
      const r=await fetch('/api/ft8/state',{cache:'no-store'});if(!r.ok)throw new Error('接收状态不可用');
      const data=await r.json();rows=data.messages||[];markObservedAnswers();render();
      receiveError='';receiving=data.active===true&&data.receiving===true;lastAudioAt=performance.now()-Math.max(0,Number(data.audio_age_ms)||0);renderProgress();
      if(data.last_qso&&data.last_qso.id!==lastQsoId){lastQsoId=data.last_qso.id;$('ft8TxStatus').textContent=`已自动记录 ${data.last_qso.callsign} · ${data.last_qso.utc}`;}
      await advanceAutomatic();
    }catch{receiving=false;receiveError='接收连接中断';renderProgress();}
  }
  function stopAutomatic(message='自动通联已停止'){
    autoArmed=false;clearInterval(autoTimer);autoTimer=null;
    if(sequenceSession){sequenceSession.stopped=true;sequenceSession.complete=message==='通联完成';}automatic=null;autoSending=false;disableTransmit?.();renderSequence();render();$('ft8AutoStatus').textContent=message;
  }
  function standardSteps(peer='',snr=null){
    const own=config.callsign.toUpperCase(),grid=config.grid.toUpperCase().slice(0,4);
    const report=Number.isFinite(snr)?Math.max(-50,Math.min(49,Math.round(snr))):null;
    const text=report==null?'':(report>=0?'+':'-')+String(Math.abs(report)).padStart(2,'0');
    return [
      {label:'交换网格',message:peer&&own&&grid?`${peer} ${own} ${grid}`:''},
      {label:'信号报告',message:peer&&own&&text?`${peer} ${own} ${text}`:''},
      {label:'确认报告',message:peer&&own&&text?`${peer} ${own} R${text}`:''},
      {label:'确认结束',message:peer&&own?`${peer} ${own} RR73`:''},
      {label:'结束问候',message:peer&&own?`${peer} ${own} 73`:''},
      {label:'呼叫 CQ',message:own&&grid?`CQ ${own} ${grid}`:''}
    ];
  }
  function updateSignalReport(session,snr){
    if(!Number.isFinite(snr))return;
    session.snr=snr;
    const steps=standardSteps(session.peer,snr);
    for(const index of [1,2]){const step=session.steps[index];if(!step.edited&&!step.sending&&!step.sent)step.message=steps[index].message;}
  }
  function renderProgress(){
    const sending=active&&transmitting,hasAudio=active&&receiving&&performance.now()-lastAudioAt<1500;
    const running=sending||hasAudio,elapsed=running?(now()%15000)/1000:0;
    const status=sending?'发射中':hasAudio?'接收中':active?'等待音频':'已停止';
    $('ft8RxStatus').textContent=receiveError||(hasAudio?'接收音频中 · UTC 15 秒时隙':active?'FT8 已启用 · 等待音频':'等待启动');
    $('ft8SlotLabel').title=`${config.callsign||'FT8'} · UTC 时隙在每分钟 00 / 15 / 30 / 45 秒切换；数值表示时隙位置，不是音频或解码完成度`;
    $('ft8SlotLabel').textContent=`${status} · 时隙 ${running?elapsed.toFixed(1):'—'} / 15 s`;
    const progress=$('ft8SlotProgress');
    progress.classList.toggle('transmitting',sending);
    progress.setAttribute('aria-label','FT8 UTC 时隙位置');
    progress.setAttribute('aria-valuetext',running?`${status}，当前 UTC 时隙已过 ${elapsed.toFixed(1)} 秒`:status);
    progress.setAttribute('aria-valuenow',elapsed.toFixed(1));
    progress.firstElementChild.style.width=`${elapsed/15*100}%`;
    const slot=sequenceSession?.nextTxSlot;
    $('ft8Cycle').textContent=`发射周期：${Number.isInteger(slot)?(slot%2?'15 / 45':'00 / 30'):'—'}`;
  }
  function renderAutoControl(){
    const control=$('ft8AutoToggle'),running=Boolean(automatic||autoArmed);
    control.checked=running;
    control.disabled=!running&&(!active||!transmitAvailable||transmitBusy||!config.callsign||!config.grid);
    control.title=running?'停止自动通联并关闭发射':!config.callsign||!config.grid?'请先在配置中填写本机呼号和网格定位':!transmitAvailable?'请先取得控制权并在配置中允许发射':'开启发射并开始当前目标通联或自动 CQ';
    renderProgress();
  }
  function renderSequence(){
    renderAutoControl();
    const container=$('ft8Sequence');
    if(!sequenceSession)sequenceSession={id:'draft',peer:'',current:5,steps:standardSteps()};
    const session=sequenceSession;
    $('ft8Target').value=session.peer||'';
    if(document.activeElement!==$('ft8Report'))$('ft8Report').value=Number.isFinite(session.snr)?Math.round(session.snr):'';
    $('ft8TargetInfo').textContent=session.peer?[session.peer,session.country,session.grid].filter(Boolean).join(' · '):'';
    $('ft8TargetInfo').title=$('ft8TargetInfo').textContent;
    $('ft8NextMessage').textContent=session.steps[session.current]?.message||'—';
    if(container.dataset.session!==session.id){
      container.replaceChildren();container.dataset.session=session.id;
      for(const [index,step] of session.steps.entries()){
        const line=document.createElement('div');line.className='ft8-sequence-step';
        const input=document.createElement('input');input.type='text';input.className='ui-input';input.maxLength=37;input.placeholder=step.label;input.value=step.message;input.title=`Tx ${index+1} · ${step.label}`;input.setAttribute('aria-label',input.title+'报文');
        input.addEventListener('input',()=>{step.message=input.value.toUpperCase();step.edited=true;if(session.current===index)$('ft8NextMessage').textContent=step.message||'—';});
        input.addEventListener('change',()=>{input.value=step.message.trim();renderSequence();});
        const radio=document.createElement('input');radio.type='radio';radio.name='ft8Next';radio.value=index;radio.setAttribute('aria-label',`下一条 Tx ${index+1}`);
        radio.onchange=()=>{session.current=index;session.nextOverride=index;renderSequence();};
        const button=document.createElement('button');button.type='button';button.className='ui-button secondary';button.textContent=`Tx ${index+1}`;button.title=`发送${step.label}（下一个 FT8 时隙）`;
        button.onclick=async()=>{
          if(autoSending||transmitBusy)return;
          if(!transmitReady){$('ft8AutoStatus').textContent='请先取得控制权并启用发射';return;}
          if(automatic&&automatic!==session)stopAutomatic();
          automatic=session;session.stopped=false;session.complete=false;session.started=now();session.stage=index<2?'await-report':index<4?'await-final':'manual';delete session.nextOverride;autoSending=true;
          try{await transmitStep(index,session);if(automatic===session)$('ft8AutoStatus').textContent=`Tx ${index+1} 已发送 · ${step.label}`;}
          catch(error){if(automatic===session)stopAutomatic(`发送中止：${error.message}`);}
          finally{if(automatic===session)autoSending=false;renderSequence();}
        };
        line.append(button,input,radio);container.append(line);
      }
    }
    $('ft8Generate').disabled=autoSending;
    [...container.querySelectorAll('.ft8-sequence-step')].forEach((element,index)=>{
      const step=session.steps[index],current=session.current===index&&!session.stopped;
      element.classList.toggle('current',current);element.classList.toggle('completed',Boolean(step.sent));
      const input=element.querySelector('input:not([type="radio"])');input.readOnly=Boolean(step.sending);
      if(document.activeElement!==input)input.value=step.message;
      const radio=element.querySelector('input[type="radio"]');radio.checked=session.current===index;radio.disabled=autoSending;
      element.querySelector('button').disabled=!transmitReady||transmitBusy||autoSending||!step.message.trim();
      if(current)element.setAttribute('aria-current','step');else element.removeAttribute('aria-current');
    });
  }
  async function transmitStep(index,session){
    if(!sender||!transmitReady||automatic!==session)throw new Error('当前发射条件未满足');
    const step=session.steps[index];session.current=index;step.sending=true;renderSequence();
    const message=step.message.trim().toUpperCase();
    try{
      if(!message)throw new Error('通联报文不能为空');
      $('ft8TxStatus').textContent=`${session.peer} · ${step.label}`;
      const audioFrequency=Number($('ft8AudioFrequency').value);
      if(!Number.isInteger(audioFrequency)||audioFrequency<200||audioFrequency>2950)throw new Error('音频频率应为 200–2950 Hz 的整数');
      await sender(message,audioFrequency,()=>automatic===session,session.continuous?session.nextTxSlot*15000:null);
      if(automatic===session){if(session.peer)markCQAnswered(session.peer,session.cqKey);render();step.sent=true;$('ft8TxStatus').textContent=`已发送：${message}`;}
    }finally{step.sending=false;renderSequence();}
  }
  function prepareTarget(peer,row){
    // Preparing a target never requires transmitter readiness.
    if(!config.callsign||!config.grid)throw new Error('请先在配置中填写本机呼号和网格定位');
    const resumeCQ=false,tokens=messageTokens(row.message),exchange=tokens[2]||'';
    let index=0;
    if(row.direction!=='TX'&&!callsignFromCQ(row.message)){
      if(exchange!=='RR73'&&/^[A-R]{2}[0-9]{2}$/.test(exchange))index=1;
      else if(/^[+-][0-9]{1,2}$/.test(exchange))index=2;
      else if(/^R[+-][0-9]{1,2}$/.test(exchange))index=3;
      else if(['RRR','RR73','73'].includes(exchange))index=4;
    }
    if(automatic||autoArmed)stopAutomatic('已选择新目标，请打开自动通联开关');
    const session={peer,id:`reply-${++sessionCounter}`,snr:row.snr,stage:['await-report','await-rreport','await-final','await-73','finish'][index],cqKey:rowKey(row),frequency:window.RadioFT8?.currentFrequency||0,started:now(),current:index,steps:standardSteps(peer,row.snr),continuous:true,resumeCQ,retries:0};
    session.country=row.country||'';session.grid=messageTokens(row.message).find(token=>token!=='RR73'&&/^[A-R]{2}[0-9]{2}$/.test(token))||'';
    sequenceSession=session;autoSending=false;
    session.nextTxSlot=Number.isInteger(row.slot)?row.slot+1:Math.floor(now()/15000)+1;
    session.nextTxSlot=futureSlot(session.nextTxSlot,now()+800);
    handledMessages.add(rowKey(row));
    $('ft8AutoStatus').textContent=`已选择 ${peer} · 报文已生成，等待开启自动通联`;renderSequence();
  }
  function completeAutomatic(session){
    if(session.resumeCQ===false)stopAutomatic('通联完成');else beginCQ();
  }
  async function advanceAutomatic(){
    if(!automatic||autoSending)return;
    if(automatic.continuous){await advanceContinuous();return;}
    const session=automatic,own=config.callsign.toUpperCase(),peer=session.peer;
    if(now()-session.started>180000){stopAutomatic('等待对方超时，自动通联已停止');return;}
    for(const row of rows.slice().reverse()){
      if(row.direction==='TX'||!row.message)continue;
      const key=rowKey(row);if(handledMessages.has(key))continue;
      const tokens=messageTokens(row.message);
      if(tokens.length<3||!tokens.slice(0,2).includes(own)||!tokens.slice(0,2).includes(peer))continue;
      const exchange=tokens.slice(2).find(token=>/^(?:R?[+-]\d{1,2}|RRR|RR73|73)$/.test(token));
      if(!exchange)continue;
      handledMessages.add(key);autoSending=true;
      try{
        if((exchange==='RRR'||exchange==='RR73'||exchange==='73')&&session.stage==='await-final'){
          await transmitStep(session.nextOverride??4,session);delete session.nextOverride;
          if(automatic!==session)return;
          stopAutomatic('通联完成');return;
        }
        if(/^[-+]\d{1,2}$/.test(exchange)&&session.stage==='await-report'){
          session.stage='await-final';$('ft8AutoStatus').textContent=`已收到 ${peer} 的报告，正在确认`;
          updateSignalReport(session,row.snr);
          await transmitStep(session.nextOverride??2,session);delete session.nextOverride;if(automatic!==session)return;session.current=4;renderSequence();$('ft8AutoStatus').textContent=`${peer} · 等待对方 RRR / RR73 / 73`;autoSending=false;return;
        }
      }catch(error){if(automatic===session)stopAutomatic(`自动通联中止：${error.message}`);return;}
      autoSending=false;
    }
  }
  function beginCQ(){
    if(!autoArmed||!transmitReady)return;
    const previousCQ=sequenceSession?.steps?.[5];
    const slot=Math.floor(now()/15000)+1;
    const session={id:`cq-${++sessionCounter}`,peer:'',continuous:true,stage:'cq',frequency:window.RadioFT8?.currentFrequency||0,started:now(),nextTxSlot:slot,current:5,retries:0,steps:standardSteps()};
    if(previousCQ?.edited)session.steps[5]={...previousCQ,sent:false,sending:false};
    automatic=session;sequenceSession=session;
    $('ft8AutoStatus').textContent='自动 CQ 已开启 · 交替时隙发射 / 接收';renderSequence();
  }
  function armContinuous(){
    if(!active||!transmitReady||transmitBusy)return;
    if(!config.callsign||!config.grid){$('ft8AutoStatus').textContent='请先在配置中填写本机呼号和网格定位';return;}
    autoArmed=true;
    for(const row of rows)handledMessages.add(rowKey(row));
    if(sequenceSession?.peer){
      const session=sequenceSession;automatic=session;session.stopped=false;session.complete=false;session.continuous=true;session.started=now();session.retries=0;
      session.nextTxSlot=Number.isInteger(session.nextTxSlot)?session.nextTxSlot:Math.floor(now()/15000)+1;
      session.nextTxSlot=futureSlot(session.nextTxSlot,now()+800);
      $('ft8AutoStatus').textContent=`${session.peer} · 等待发射时隙`;renderSequence();
    }else beginCQ();clearInterval(autoTimer);autoTimer=setInterval(()=>{advanceContinuous().catch(error=>stopAutomatic(`自动通联中止：${error.message}`));},400);
  }
  async function advanceContinuous(){
    if(!autoArmed||!transmitReady||autoSending||!automatic?.continuous)return;
    const session=automatic,own=config.callsign.toUpperCase();
    for(const row of rows){
      const key=rowKey(row);if(row.direction==='TX'||handledMessages.has(key))continue;
      handledMessages.add(key);
      if(!Number.isFinite(row.received_at)||now()/1000-row.received_at>25||row.received_at*1000<session.started)continue;
      const tokens=messageTokens(row.message);
      if(tokens.length<3||tokens[0]!==own||!/[A-Z]/.test(tokens[1])||!/[0-9]/.test(tokens[1]))continue;
      const peer=tokens[1],exchange=tokens[2];
      if(session.peer&&session.peer!==peer)continue;
      if(!session.peer){
        if(exchange==='RR73'||!/^(?:[A-R]{2}[0-9]{2}|R?[+-][0-9]{1,2})$/.test(exchange))continue;
        session.peer=peer;session.country=row.country||'';session.grid=exchange!=='RR73'&&/^[A-R]{2}[0-9]{2}$/.test(exchange)?exchange:'';session.snr=row.snr;session.steps=standardSteps(peer,row.snr);session.id=`qso-${++sessionCounter}`;session.retries=0;
        if(Number.isInteger(row.slot)){session.nextTxSlot=row.slot+1;session.nextTxSlot=futureSlot(session.nextTxSlot,now()+800);}
      }
      if(/^(?:[A-R]{2}[0-9]{2}|R?[+-][0-9]{1,2}|RRR|RR73|73)$/.test(exchange))updateSignalReport(session,row.snr);
      const previous=session.current;
      if(exchange!=='RR73'&&/^[A-R]{2}[0-9]{2}$/.test(exchange)&&['cq','await-report'].includes(session.stage)){session.current=1;session.stage='await-rreport';}
      else if(/^[+-][0-9]{1,2}$/.test(exchange)&&['cq','await-report','await-rreport'].includes(session.stage)){session.current=2;session.stage='await-final';}
      else if(/^R[+-][0-9]{1,2}$/.test(exchange)&&['cq','await-rreport','await-report','await-final'].includes(session.stage)){session.current=3;session.stage='await-73';}
      else if(['RRR','RR73','73'].includes(exchange)&&session.peer){
        if(session.stage==='await-73'&&session.steps[3].sent){completeAutomatic(session);return;}
        if(session.stage!=='await-final')continue;
        session.current=4;session.stage='finish';
      }else continue;
      if(previous!==session.current)session.retries=0;
      $('ft8AutoStatus').textContent=`${session.peer} · 下一条 Tx ${session.current+1} · ${session.steps[session.current].label}`;renderSequence();
    }
    if(automatic!==session||transmitBusy)return;
    if(session.peer&&session.retries>=6){$('ft8TxStatus').textContent=`${session.peer} 等待应答超时`;if(session.resumeCQ===false)stopAutomatic('等待应答超时，自动通联已停止');else beginCQ();return;}
    session.nextTxSlot=futureSlot(session.nextTxSlot,now()-500);
    if(session.nextTxSlot*15000-now()>900)return;
    autoSending=true;
    try{
      const index=session.nextOverride??session.current;delete session.nextOverride;
      await transmitStep(index,session);
      if(automatic!==session)return;
      session.retries++;session.nextTxSlot+=2;
      if(session.stage==='finish'){completeAutomatic(session);return;}
      $('ft8AutoStatus').textContent=session.peer?`${session.peer} · 等待应答（Tx ${index+1}）`:'CQ 已发送 · 接收应答中';
    }catch(error){if(automatic===session)stopAutomatic(`自动通联中止：${error.message}`);}
    finally{autoSending=false;renderSequence();}
  }
  async function setMode(on){
    if(active===on)return;active=on;receiving=false;lastAudioAt=-Infinity;receiveError='';$('ft8Panel').hidden=!on;$('ft8Scope').hidden=!on;
    document.querySelector('.center-column').classList.toggle('ft8-layout',on);
    if(on){disableTransmit?.();$('ft8AutoStatus').textContent='';renderAutoControl();clearInterval(progressTimer);progressTimer=setInterval(renderProgress,100);}else{clearInterval(progressTimer);progressTimer=null;}
    if(!on){stopAutomatic('FT8 模式已关闭');clearInterval(poll);poll=null;fetch('/api/ft8/active',{method:'POST',headers:{'Content-Type':'application/json','X-Receiver-Client':client},body:JSON.stringify({active:false})}).catch(()=>{});return;}
    try{const r=await fetch('/api/ft8/active',{method:'POST',headers:{'Content-Type':'application/json','X-Receiver-Client':client},body:JSON.stringify({active:true})});if(!r.ok){const d=await r.json();throw new Error(d.detail||'无法启动接收');}poll=setInterval(readState,300);await readState();}
    catch(error){active=false;receiveError=error.message;renderProgress();}
  }
  async function loadConfig(){try{const r=await fetch('/api/ft8/settings');if(r.ok){config=await r.json();if(sequenceSession?.id==='draft')sequenceSession=null;}}catch{}render();renderSequence();}
  for(const id of ['ft8All','ft8QsoTraffic'])$(id).addEventListener('dblclick',event=>{
    const entry=event.target.closest('.ft8-contact-record');if(!entry)return;
    const row=rows.find(item=>rowKey(item)===entry.dataset.recordKey);if(!row)return;
    try{prepareTarget(entry.dataset.contactPeer,row);}catch(error){$('ft8AutoStatus').textContent=error.message;}
  });
  $('ft8Report').onchange=()=>{
    if(!sequenceSession||$('ft8Report').value===''||!$('ft8Report').checkValidity())return;
    const session=sequenceSession;session.snr=Number($('ft8Report').value);
    const steps=standardSteps(session.peer,session.snr);
    for(const index of [1,2])if(!session.steps[index].sending){session.steps[index].message=steps[index].message;session.steps[index].edited=true;}
    renderSequence();
  };
  $('ft8Generate').onclick=()=>{if(autoSending||!sequenceSession)return;sequenceSession.steps=standardSteps(sequenceSession.peer,sequenceSession.snr);delete $('ft8Sequence').dataset.session;renderSequence();};
  $('ft8SequenceToggle').onclick=()=>{const collapsed=!$('ft8Sequence').hidden;$('ft8Sequence').hidden=collapsed;$('ft8SequenceToggle').textContent=collapsed?'展开':'收起';$('ft8SequenceToggle').setAttribute('aria-expanded',String(!collapsed));};
  $('ft8AutoToggle').onchange=()=>{if(!$('ft8AutoToggle').checked)stopAutomatic();else {if(!active||!transmitAvailable||transmitBusy||!config.callsign||!config.grid){renderAutoControl();return;}enableTransmit?.();if(!autoArmed)armContinuous();renderAutoControl();}};
  window.RadioFT8={setMode,bind(options){client=options.client;sender=options.send;enableTransmit=options.enableTransmit||null;disableTransmit=options.disableTransmit||null;},transmitSwitchChanged(enabled){if(!active)return;if(enabled){if(!autoArmed)armContinuous();if(!autoArmed)disableTransmit?.();}else if(automatic||autoArmed)stopAutomatic();},frequency:()=>window.RadioFT8.currentFrequency||0,onFrequency(value){this.currentFrequency=value;if(automatic&&automatic.frequency&&value&&value!==automatic.frequency)stopAutomatic('频率已改变，自动通联已停止');},setEnabled(value,busy=false,available=value,sending=false){const wasReady=transmitReady;transmitReady=Boolean(value);transmitAvailable=Boolean(available);transmitBusy=Boolean(busy);transmitting=sending===true;if(!transmitReady&&(automatic||autoArmed))stopAutomatic('发射开关关闭或发射条件变化，自动通联已停止');if(transmitReady&&!wasReady&&!automatic)$('ft8AutoStatus').textContent='';render();renderSequence();},refresh(){document.getElementById('tuneMode')?.dispatchEvent(new Event('ft8-refresh'));},loadConfig};
  loadConfig();
})();
