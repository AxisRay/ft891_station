/* Streaming international Morse decoder and CW panel. */
(function(root){
'use strict';
const table={};
'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'.split('').forEach((ch,i)=>{table[ch]='.- -... -.-. -.. . ..-. --. .... .. .--- -.- .-.. -- -. --- .--. --.- .-. ... - ..- ...- .-- -..- -.-- --.. ----- .---- ..--- ...-- ....- ..... -.... --... ---.. ----.'.split(' ')[i];});
Object.assign(table,{'.':'.-.-.-',',':'--..--','?':'..--..','/':'-..-.','=':'-...-','+':'.-.-.','-':'-....-','@':'.--.-.','(':'-.--.',')':'-.--.-',':':'---...',"'":'.----.','"':'.-..-.','!':'-.-.--','&':'.-...','_':'..--.-'});
function mount({getState,getAudio,getPlayback,api,notify,isRemote,onBusy,isBusy,clientId}){
 if(!isRemote)return {refresh(){},feed(){},reset(){},stop(){},get sending(){return false;}};
 const $=id=>document.getElementById(id);
 const panel=document.createElement('section');panel.id='cwPanel';panel.className='rtty-panel cw-panel';panel.hidden=true;panel.setAttribute('aria-label','CW 收发');
 panel.innerHTML=`<div class="rtty-columns"><div class="rtty-receive"><div class="rtty-text-tools"><span>接收解码</span><div><button id="cwCopy" type="button">复制</button><button id="cwClear" type="button">清除</button></div></div><div class="cw-received-stack"><section class="cw-output-block"><span>字符</span><pre id="cwReceived" class="rtty-received" aria-live="polite"></pre></section><section class="cw-output-block"><span>点划</span><pre id="cwMorse" class="rtty-received" aria-live="polite"></pre></section></div></div><div class="rtty-transmit"><div class="rtty-text-tools"><span>发射记录</span><div class="rtty-heading-actions cw-footer-actions"><span id="cwStatus">开始收听后解码</span><button id="cwConfigOpen" type="button" aria-haspopup="dialog" aria-controls="cwConfigDialog">配置</button></div></div><div id="cwHistory" class="rtty-history" role="log"></div><label class="rtty-compose">发射文本<textarea id="cwMessage" rows="2" maxlength="200" placeholder="输入 CW 文本，连续空格可延长停顿"></textarea></label><div class="rtty-send-actions"><button id="cwSend" class="rtty-send" type="button">发送 CW</button><button id="cwStop" type="button" hidden>停止发送</button></div></div></div><div class="cw-quick-row"><div class="rtty-text-tools"><span>快捷填入</span><button id="cwQsoSettings" type="button" title="设置通联模板" aria-haspopup="dialog" aria-controls="cwQsoDialog">通联</button><button id="cwQuickSettings" type="button" title="配置快捷内容" aria-label="配置快捷内容" aria-haspopup="dialog" aria-controls="cwQuickDialog"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M4 6h16M4 12h16M4 18h16"/><circle cx="9" cy="6" r="2" fill="var(--panel)"/><circle cx="15" cy="12" r="2" fill="var(--panel)"/><circle cx="9" cy="18" r="2" fill="var(--panel)"/></svg></button></div><div id="cwQuickList" class="cw-shortcuts"></div></div>`;
 panel.querySelector('.rtty-transmit').append(panel.querySelector('.cw-quick-row'));
 $('rttyPanel').after(panel);
 const dialog=document.createElement('dialog');dialog.id='cwConfigDialog';dialog.setAttribute('aria-labelledby','cwConfigTitle');dialog.className='rtty-config-dialog';dialog.innerHTML=`<form id="cwConfigForm"><h2 id="cwConfigTitle">CW 配置</h2><div class="rtty-options"><label>解码器<select id="cwDecoder"><option value="fldigi">fldigi · 传统</option><option value="morseformer">morseformer · 神经网络</option></select></label><label>速率 · WPM<input id="cwWpm" title="发射速率；fldigi 解码初始速率，morseformer 自动估速" type="number" min="5" max="30" step="1" value="20" required></label><label>解码音调 · Hz<input id="cwTone" type="number" min="300" max="1500" step="10" value="700" required></label><label>解码降噪<select id="cwNoise"><option value="off">关闭</option><option value="nnr_cw">NNR CW 专用模型</option></select></label></div><div class="dialog-actions"><button type="button" id="cwConfigCancel">取消</button><button type="submit">保存</button></div></form>`;document.body.append(dialog);
 const quickDialog=document.createElement('dialog');quickDialog.id='cwQuickDialog';quickDialog.className='rtty-config-dialog cw-quick-dialog';quickDialog.setAttribute('aria-labelledby','cwQuickDialogTitle');quickDialog.innerHTML=`<h2 id="cwQuickDialogTitle">快捷内容配置</h2><div class="cw-quick-table-scroll"><table class="cw-quick-table"><thead><tr><th>名称</th><th>填入内容</th><th>操作</th></tr></thead><tbody id="cwQuickManager"></tbody></table></div><p id="cwQuickTableStatus" class="cw-quick-table-status" role="status"></p><div class="dialog-actions"><button id="cwQuickAdd" type="button">新增行</button><button id="cwQuickDone" type="button">关闭</button></div>`;document.body.append(quickDialog);
 const qsoDialog=document.createElement('dialog');qsoDialog.id='cwQsoDialog';qsoDialog.className='rtty-config-dialog cw-quick-dialog';qsoDialog.setAttribute('aria-labelledby','cwQsoTitle');qsoDialog.innerHTML=`<form id="cwQsoForm"><h2 id="cwQsoTitle">CW 通联模板</h2><p class="cw-qso-help">选择通联发起方式，填写双方资料后生成快捷按钮。点击按钮只会填入发射框，不会自动发射。</p><div class="rtty-options cw-qso-fields"><label>通联方式<select name="mode"><option value="cq">我发起 CQ</option><option value="answer">应答对方 CQ</option></select></label><label>我的呼号<input name="mycall" maxlength="12" required></label><label>我的姓名<input name="myname" maxlength="24"></label><label>我的 QTH<input name="myqth" maxlength="32"></label><label>对方呼号<input name="theircall" maxlength="12"></label><label>对方姓名<input name="theirname" maxlength="24"></label><label>对方 QTH<input name="theirqth" maxlength="32"></label><label>发送的 RST<input name="sentrst" maxlength="3" value="599"></label><label>收到的 RST<input name="receivedrst" maxlength="3" value="599"></label><label>电台设备<input name="rig" maxlength="32"></label><label>天线 / 功率<input name="antenna" maxlength="40"></label></div><div class="dialog-actions"><button id="cwQsoCancel" type="button">取消</button><button type="submit">保存并生成按钮</button></div></form>`;document.body.append(qsoDialog);
 function read(key,fallback){try{return JSON.parse(localStorage.getItem(key))??fallback;}catch{return fallback;}}
 const shortcutsKey='radio.cw.shortcuts';let shortcuts=read(shortcutsKey,[]);if(!Array.isArray(shortcuts))shortcuts=[];
 const qsoKey='radio.cw.qso',qsoDefaults={mode:'cq',mycall:'',myname:'',myqth:'',theircall:'',theirname:'',theirqth:'',sentrst:'599',receivedrst:'599',rig:'',antenna:''};let savedQso=read(qsoKey,{});if(!savedQso||typeof savedQso!=='object'||Array.isArray(savedQso))savedQso={};let qso={...qsoDefaults,...savedQso};if(!['cq','answer'].includes(qso.mode))qso.mode='cq';
 if(localStorage.getItem(shortcutsKey)===null){shortcuts=[
  {name:'呼叫 CQ',text:'CQ CQ CQ DE MYCALL MYCALL K'},
  {name:'报告 599',text:'UR RST 599 599 K'},
  {name:'确认 73',text:'R TU 73 SK'}
 ];save(shortcutsKey,shortcuts);}
 shortcuts=shortcuts.filter(row=>row&&typeof row.name==='string'&&typeof row.text==='string').slice(0,40).map(row=>({name:row.name.slice(0,40),text:row.text.slice(0,200),...(row.source==='qso'?{source:'qso'}:{})}));
 let history=read('radio.cw.history',[]);if(!Array.isArray(history))history=[];
 history=history.filter(row=>row&&typeof row.text==='string'&&typeof row.status==='string'&&Number.isFinite(new Date(row.time).getTime())).slice(-100);
 for(const row of history)if(row.status==='正在发送')row.status='会话中断 · 请确认电台状态';
 let sending=false,stopping=false,quickRows=[],quickRevision=0,qsoRevision=0,quickSignature='';
 const config=read('radio.cw.config',{});let wpm=Number(config?.wpm)||20,tone=Number(config?.tone)||700,noiseReduction=config?.noise_reduction===true,decoderName=config?.decoder==='morseformer'?'morseformer':'fldigi';
 wpm=Math.min(30,Math.max(5,Math.round(wpm)));tone=Math.min(1500,Math.max(300,tone));
 let sidetone=null,finishedMonitor=null;
 function silence(){if(!sidetone)return;try{sidetone.osc.stop();sidetone.osc.disconnect();sidetone.gain.disconnect();}catch{}sidetone=null;}
 function monitor(){
  const playback=getPlayback(),state=getState(),tx=state?.cw_monitor;
  if(stopping||!playback||!tx||tx.started===finishedMonitor||!state.owned||!state.transmit_enabled||state.receiver.mode!=='CW'||!state.rig.online||document.hidden){silence();return;}
  if(sidetone&&sidetone.context===playback.context&&sidetone.id===tx.started)return;
  silence();
  const context=playback.context,osc=context.createOscillator(),gain=context.createGain();
  osc.frequency.value=tone;gain.gain.value=0;osc.connect(gain);gain.connect(playback.gain);
  const now=context.currentTime,level=.18,ramp=.003;
  if(tx.pulses){let offset=0;for(const [active,duration] of tx.pulses){const end=offset+duration;if(active&&end>tx.elapsed){const start=now+Math.max(0,offset-tx.elapsed),stop=now+end-tx.elapsed;gain.gain.setValueAtTime(0,start);gain.gain.linearRampToValueAtTime(level,Math.min(start+ramp,stop));gain.gain.setValueAtTime(level,Math.max(start,stop-ramp));gain.gain.linearRampToValueAtTime(0,stop);}offset=end;}}
  else{gain.gain.setValueAtTime(0,now);gain.gain.linearRampToValueAtTime(level,now+ramp);}
  osc.start();osc.stop(now+Math.max(.01,(tx.pulses?tx.pulses.reduce((sum,pulse)=>sum+pulse[1],0):60)-tx.elapsed));sidetone={context,osc,gain,id:tx.started};
 }
 function permitted(){const s=getState();return Boolean((sending||!isBusy())&&isRemote&&s?.owned&&s.receiver.mode==='CW'&&s.transmit_enabled&&s.station_mode==='transceive'&&s.rig.online&&!s.demo&&(sending||s.rig.tx===false));}
 function save(key,value){try{localStorage.setItem(key,JSON.stringify(value));return true;}catch{notify('浏览器无法保存 CW 配置或记录');return false;}}
 const historyDetail=document.createElement('div');historyDetail.id='cwHistoryDetail';historyDetail.className='history-detail';historyDetail.setAttribute('popover','auto');historyDetail.setAttribute('role','status');document.body.append(historyDetail);
 function historyStatus(value){
  const button=document.createElement('button');button.type='button';
  const kind=value==='发送结束'?'success':value==='正在发送'?'pending':'failure';
  button.className='history-status '+kind;button.textContent=kind==='success'?'✓':kind==='pending'?'…':'×';
  button.title=value;button.setAttribute('aria-label',value);button.setAttribute('aria-controls','cwHistoryDetail');button.setAttribute('aria-haspopup','true');
  button.onclick=()=>{
   if(typeof historyDetail.showPopover!=='function'){notify(value);return;}
   if(historyDetail.matches(':popover-open'))historyDetail.hidePopover();
   historyDetail.textContent=value;historyDetail.showPopover();
   const anchor=button.getBoundingClientRect(),box=historyDetail.getBoundingClientRect();
   historyDetail.style.left=Math.max(12,Math.min(anchor.left,innerWidth-box.width-12))+'px';
   historyDetail.style.top=Math.max(12,Math.min(anchor.bottom+6,innerHeight-box.height-12))+'px';
  };
  return button;
 }
 function renderHistory(){const container=$('cwHistory');container.replaceChildren();if(!history.length){container.textContent='暂无发射记录';return;}for(const row of history){const item=document.createElement('div');item.className='rtty-history-entry';const heading=document.createElement('div');heading.className='rtty-history-heading';const time=document.createElement('time');time.dateTime=new Date(row.time).toISOString();time.textContent=new Date(row.time).toLocaleString('zh-CN',{hour12:false});const status=historyStatus(row.status);heading.append(time,status);const text=document.createElement('pre');text.textContent=row.text;item.append(heading,text);container.append(item);}container.scrollTop=container.scrollHeight;}
 function valid(text){return [...text.toUpperCase()].every(ch=>/\s/.test(ch)||table[ch]);}
 function renderQuick(){
  const signature=quickRevision+'/'+qsoRevision+'/'+(sending||!permitted());if(signature===quickSignature)return;quickSignature=signature;
  const container=$('cwQuickList');container.replaceChildren();
  for(const row of shortcuts){const send=document.createElement('button');send.type='button';send.className='cw-shortcut-send';send.textContent=row.name;send.title='填入：'+row.text;send.disabled=sending;send.onclick=()=>{if(sending)return;$('cwMessage').value=row.text;$('cwMessage').focus();refresh();};container.append(send);}
 }
 function qsoMessages(){
  const clean=value=>String(value||'').trim().toUpperCase().replace(/[^A-Z0-9/ ]/g,'').replace(/\s+/g,' '),my=clean(qso.mycall),them=clean(qso.theircall),name=clean(qso.myname),place=clean(qso.myqth),theirName=clean(qso.theirname),theirPlace=clean(qso.theirqth),sent=clean(qso.sentrst)||'599',received=clean(qso.receivedrst)||'599',rig=clean(qso.rig),antenna=clean(qso.antenna);
  if(!my)return [];
  const messages=[];if(qso.mode==='answer'){if(them)messages.push(['应答对方 CQ',`${them} DE ${my} ${my} K`]);}else messages.push(['呼叫 CQ',`CQ CQ CQ DE ${my} ${my} K`]);
  if(them){const ownInfo=[`UR RST ${sent} ${sent}`,name&&`NAME IS ${name}`,place&&`QTH ${place}`].filter(Boolean).join(' ');messages.push(['报告与资料',`${them} DE ${my} TNX FER CALL ${ownInfo} HW CPY? K`]);
   const receivedInfo=[`TNX FER RST ${received}`,theirName&&`NAME ${theirName}`,theirPlace&&`QTH ${theirPlace}`].filter(Boolean).join(' ');messages.push(['确认对方资料',`${them} DE ${my} R ${receivedInfo} TU K`]);
   const equipment=[rig&&`RIG ${rig}`,antenna&&`ANT ${antenna}`].filter(Boolean).join(' ');if(equipment)messages.push(['设备信息',`${them} DE ${my} ${equipment} HW? K`]);
   messages.push(['结束通联',`${them} DE ${my} TNX FER QSO 73 ES HPE CUAGN DE ${my} SK`]);
  }
  return messages.map(([label,text])=>[label,text.slice(0,200)]);
 }
 function syncQsoShortcuts(){
  const legacyDefaults=[['呼叫 CQ','CQ CQ CQ DE MYCALL MYCALL K'],['报告 599','UR RST 599 599 K'],['确认 73','R TU 73 SK']];
  const retained=shortcuts.filter(row=>row.source!=='qso'&&!legacyDefaults.some(([name,text])=>row.name===name&&row.text===text));
  const generated=qsoMessages().map(([label,text])=>({name:('通联 · '+label).slice(0,40),text,source:'qso'}));
  if(retained.length+generated.length>40)return false;
  const next=[...retained,...generated];if(!save(shortcutsKey,next))return false;
  shortcuts=next;quickRevision++;quickSignature='';return true;
 }
 function normalizeQuick(row){return {name:row.name.trim(),text:row.text.trim().toUpperCase()};}
 function validateQuick(row){const value=normalizeQuick(row);if(!value.name||!value.text||!valid(value.text)){$('cwQuickTableStatus').textContent='请填写名称和有效 CW 文本（英文字母、数字及常用标点）';return null;}return value;}
 function saveQuickRow(row){
  const value=validateQuick(row);if(!value)return;
  const next=shortcuts.slice(),index=next.indexOf(row.saved);if(index<0)next.push(value);else next[index]=value;
  if(!save('radio.cw.shortcuts',next)){$('cwQuickTableStatus').textContent='保存失败，请检查浏览器存储';return;}
  shortcuts=next;row.saved=value;row.name=value.name;row.text=value.text;row.editing=false;quickRevision++;renderQuick();renderQuickManager();$('cwQuickTableStatus').textContent='已保存 '+value.name;
 }
 function deleteQuickRow(row){
  if(row.saved){const next=shortcuts.filter(value=>value!==row.saved);if(!save('radio.cw.shortcuts',next)){$('cwQuickTableStatus').textContent='删除失败，请检查浏览器存储';return;}shortcuts=next;quickRevision++;renderQuick();}
  quickRows=quickRows.filter(value=>value!==row);renderQuickManager();$('cwQuickTableStatus').textContent='已删除该行';
 }
 const quickIcons={add:'<path d="M12 5v14M5 12h14"/>',edit:'<path d="m16 3 5 5-12 12-6 1 1-6Z"/><path d="m14 5 5 5"/>',confirm:'<path d="m4 12 5 5L20 6"/>',cancel:'<path d="m6 6 12 12M18 6 6 18"/>',remove:'<path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7"/>'};
 function quickIcon(kind){return '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+quickIcons[kind]+'</svg>';}
 function quickAction(kind,label,action){const button=document.createElement('button');button.type='button';button.innerHTML=quickIcon(kind);button.title=label;button.setAttribute('aria-label',label);if(kind==='remove')button.className='danger';button.onclick=action;return button;}
 function cancelQuickRow(row){if(!row.saved){quickRows=quickRows.filter(value=>value!==row);}else{row.name=row.saved.name;row.text=row.saved.text;row.editing=false;}renderQuickManager();$('cwQuickTableStatus').textContent='已取消修改';}
 function renderQuickManager(){
  const container=$('cwQuickManager');container.replaceChildren();
  if(!quickRows.length){const row=document.createElement('tr'),cell=document.createElement('td');cell.colSpan=3;cell.className='muted';cell.textContent='暂无快捷内容，点击 + 新增';row.append(cell);container.append(row);}
  quickRows.forEach((row,index)=>{
   const item=document.createElement('tr'),nameCell=document.createElement('td'),textCell=document.createElement('td'),actions=document.createElement('td');item.classList.toggle('editing',Boolean(row.editing));
   if(row.editing){
    for(const [field,cell,limit,label] of [['name',nameCell,40,'名称'],['text',textCell,200,'发送内容']]){const input=document.createElement('input');input.type='text';input.maxLength=limit;input.value=row[field].replace(/\r?\n/g,' ');row[field]=input.value;input.placeholder=label;input.setAttribute('aria-label','第 '+(index+1)+' 行'+label);input.oninput=()=>{row[field]=input.value;$('cwQuickTableStatus').textContent='编辑完成后点击 ✓ 确认';};input.onkeydown=event=>{if(event.isComposing)return;if(event.key==='Enter'){event.preventDefault();saveQuickRow(row);}else if(event.key==='Escape'){event.preventDefault();event.stopPropagation();cancelQuickRow(row);}};cell.append(input);}
   }else{
    for(const [value,cell] of [[row.name,nameCell],[row.text,textCell]]){const text=document.createElement('span');text.className='cw-quick-cell-text';text.textContent=value.replace(/\r?\n/g,' ');text.title=value;cell.append(text);}
   }
   const buttons=document.createElement('div');buttons.className='cw-quick-table-actions';
   if(row.editing){buttons.append(quickAction('confirm','确认并保存',()=>saveQuickRow(row)));}
   else{buttons.append(quickAction('edit','编辑',()=>{row.editing=true;renderQuickManager();$('cwQuickManager').children[index].querySelector('input').focus();$('cwQuickTableStatus').textContent='编辑完成后点击 ✓ 确认';}));}
   buttons.append(quickAction('remove','删除',()=>deleteQuickRow(row)));actions.append(buttons);item.append(nameCell,textCell,actions);container.append(item);
  });
  $('cwQuickAdd').disabled=quickRows.length>=40;
 }
 function refresh(){
  monitor();const s=getState(),rx=s?.cw_decode;
  panel.hidden=!isRemote||s?.receiver.mode!=='CW'||!['CW','auto'].includes($('tuneMode').value);
  if(rx&&!dialog.open){tone=rx.tone||700;wpm=rx.wpm||20;noiseReduction=rx.noise_reduction===true;decoderName=rx.decoder==='morseformer'?'morseformer':'fldigi';}
  if(rx&&$('cwReceived').textContent!==rx.text){const output=$('cwReceived'),atEnd=output.scrollHeight-output.scrollTop-output.clientHeight<32;output.textContent=rx.text||'';if(atEnd)output.scrollTop=output.scrollHeight;}
  if(rx){const morse=rx.decoder==='morseformer'?'MorseFormer 暂不提供点划数据':(rx.morse_text||'');if($('cwMorse').textContent!==morse){const output=$('cwMorse'),atEnd=output.scrollHeight-output.scrollTop-output.clientHeight<24;output.textContent=morse;if(atEnd)output.scrollTop=output.scrollHeight;}}
  $('cwSend').disabled=sending||!permitted()||!$('cwMessage').value.trim();$('cwStop').hidden=!sending;$('cwStop').disabled=stopping;$('cwMessage').disabled=sending;$('cwConfigOpen').disabled=sending||!s?.owned;
  $('cwStatus').textContent=sending?(stopping?'正在停止':'CW 正在发送'):!s?.owned?'取得控制权后解码':rx?.noise_error?'解码器错误 · '+rx.noise_error:rx?.active?(rx.decoder==='morseformer'?'morseformer · 约4秒延迟':'fldigi · '+(rx.estimated_wpm||wpm)+' WPM')+(rx.noise_active?' · NNR CW':''):'CW 等待接收';
  $('cwStatus').title=$('cwStatus').textContent;renderQuick();
 }
 async function stop(){if(!sending||stopping)return;stopping=true;silence();refresh();try{await api('rig/cw/stop');}catch(error){stopping=false;notify(error.message);refresh();}}
 async function sendText(raw){if(sending||!permitted())return;const text=raw.trim().toUpperCase().replace(/\r\n/g,'\n').replace(/\s/g,' ');if(!text)return;if(!valid(text)){notify('CW 支持英文字母、数字及常用标点');return;}const s=getState();if(s.rig.tx!==false)return;const units=[...text].reduce((sum,ch,index)=>{if(ch===' ')return sum;const code=table[ch];let spaces=0;while(text[index+1+spaces]===' ')spaces++;return sum+[...code].reduce((n,bit)=>n+(bit==='.'?1:3),0)+code.length-1+(spaces?7*spaces:3);},0);if(units*1.2/wpm>55){notify('单次 CW 发射最多 55 秒，请缩短文本或提高速率');return;}sending=true;stopping=false;onBusy(true);const record={time:Date.now(),text,status:'正在发送'};history.push(record);history=history.slice(-100);save('radio.cw.history',history);renderHistory();refresh();try{await api('rig/cw',{text,wpm});record.status='发送结束';if($('cwMessage').value.trim().toUpperCase()===text)$('cwMessage').value='';}catch(error){record.status=(stopping?'已请求停止 · ':'发送失败 · ')+error.message;try{await api('rig/cw/stop');}catch{record.status+=' · 停止未确认';}notify(error.message);}finally{finishedMonitor=getState()?.cw_monitor?.started;silence();sending=false;stopping=false;onBusy(false);save('radio.cw.history',history);renderHistory();refresh();}}
 $('cwQuickAdd').onclick=()=>{if(quickRows.length>=40)return;quickRows.push({name:'',text:'',saved:null,editing:true});renderQuickManager();$('cwQuickManager').lastElementChild.querySelector('input').focus();$('cwQuickTableStatus').textContent='已新增一行，填写后保存';};
 $('cwQsoSettings').onclick=()=>{const form=$('cwQsoForm');for(const field of form.elements)if(field.name)field.value=qso[field.name]||'';qsoDialog.showModal();};$('cwQsoCancel').onclick=()=>qsoDialog.close();$('cwQsoForm').onsubmit=event=>{event.preventDefault();const form=event.currentTarget,next={};for(const field of form.elements)if(field.name)next[field.name]=field.name==='mode'?field.value:field.value.trim().toUpperCase();next.mycall=next.mycall.replace(/[^A-Z0-9/]/g,'');if(!next.mycall){notify('请填写有效的本台呼号');return;}if(!save(qsoKey,next)){notify('保存失败，请检查浏览器存储');return;}qso=next;qsoRevision++;if(!syncQsoShortcuts()){notify('通联资料已保存，但快捷内容未更新；请在快捷内容配置中腾出空间后重试');return;}qsoDialog.close();renderQuick();notify('通联模板已保存并更新快捷内容');};
 $('cwQuickSettings').onclick=()=>{quickRows=shortcuts.map(row=>({name:row.name,text:row.text,saved:row,editing:false}));renderQuickManager();$('cwQuickTableStatus').textContent='点击铅笔编辑，点击 ✓ 确认保存';quickDialog.showModal();};
 $('cwQuickDone').onclick=()=>{if(quickRows.some(row=>row.editing)){$('cwQuickTableStatus').textContent='请先确认或删除正在编辑的行';return;}quickDialog.close();};
 $('cwMessage').oninput=refresh;$('cwSend').onclick=()=>sendText($('cwMessage').value);$('cwStop').onclick=stop;
 $('cwClear').onclick=async()=>{try{await api('receiver/cw/clear');}catch(error){notify(error.message);}};
 $('cwCopy').onclick=async()=>{try{await navigator.clipboard.writeText($('cwReceived').textContent);notify('已复制 CW 接收文本');}catch{notify('无法访问剪贴板');}};
 $('cwConfigOpen').onclick=()=>{$('cwDecoder').value=decoderName;$('cwWpm').value=wpm;$('cwTone').value=tone;$('cwNoise').value=noiseReduction?'nnr_cw':'off';dialog.showModal();};$('cwConfigCancel').onclick=()=>dialog.close();$('cwConfigForm').onsubmit=async event=>{event.preventDefault();const config={decoder:$('cwDecoder').value,wpm:Number($('cwWpm').value),tone:Number($('cwTone').value),noise_reduction:$('cwNoise').value==='nnr_cw'};const button=event.submitter;if(button)button.disabled=true;try{await api('receiver/cw/config',config);save('radio.cw.config',config);wpm=config.wpm;tone=config.tone;noiseReduction=config.noise_reduction;decoderName=config.decoder;dialog.close();}catch(error){notify(error.message);}finally{if(button)button.disabled=false;}};
 document.addEventListener('visibilitychange',()=>{if(document.hidden){silence();stop();}});window.addEventListener('pagehide',()=>{if(sending)fetch('/api/rig/cw/stop',{method:'POST',headers:{'X-Receiver-Client':clientId},keepalive:true}).catch(()=>{});});
 renderHistory();refresh();return {refresh,monitor,reset(){},stop,get sending(){return sending;}};
}
root.RadioCW={mount};
})(globalThis);
