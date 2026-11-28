'use strict';
document.documentElement.classList.toggle('kiosk',new URLSearchParams(location.search).get('kiosk')==='1');
const $ = (id) => document.getElementById(id);
const remote = document.querySelector('.receiver').classList.contains('remote');
const phoneLayout=matchMedia('(max-width:600px)');
function placeAudioSpectrum(){
  document.documentElement.classList.toggle('remote-phone',remote&&phoneLayout.matches);
}
phoneLayout.addEventListener('change',placeAudioSpectrum);
placeAudioSpectrum();
const clientId=Array.from(crypto.getRandomValues(new Uint8Array(16)),v=>v.toString(16).padStart(2,'0')).join('');
$('remoteControls').hidden = !remote;
$('txPanel').hidden = !remote;
let state = null, connected = false, ws, reconnect, history = [], latest = null, audio = null;
const rttyDecoder=new RadioRTTY.Decoder({baud:45.45,mark:2125,shift:170,ontext:value=>{$('rttyReceived').textContent=value;$('rttyReceived').scrollTop=$('rttyReceived').scrollHeight;}});
let sstvSending=false,sstvCancel=false,sstvLoaded=false;
let rttySending=false,rttyCancel=false,cwSending=false,cwPanel=null;
let frontendBusy=false;
let frontendPending=null;
const frontendErrors={ipo:false,att:false};
let latencyPending=null,latencySequence=0;
let leaseHeld = false, canResume = false, heartbeatPending = false;
const editingRanges=new Map();
document.addEventListener('pointerdown',event=>{
  if(event.target.matches?.('input[type="range"]'))editingRanges.set(event.target,event.pointerId);
},true);
for(const type of ['pointerup','pointercancel','lostpointercapture'])document.addEventListener(type,event=>{
  // Native range change events must finish before CAT may restore its value.
  setTimeout(()=>{for(const [input,id] of editingRanges)if(id===event.pointerId)editingRanges.delete(input);},0);
},true);
window.addEventListener('blur',()=>editingRanges.clear());
let autoAcquireStarted=false,acquireInFlight=false;
let audioStarting=false,audioGeneration=0;
$('audioSource').value=localStorage.getItem('radio.audio.source')==='rig'?'rig':'sdr';
let lastBand = null, wasIndependent = null, lastRowTime = 0, lastFrameTime = 0;
let previewFrequency=null, desiredTune=null, tuneInFlight=false, tuneTimer=null, drag=null;
let tuneRevision=0,acceptEpochReset=true;
let shownDial=null, dialAnimation=0;
let powerPending=null,powerSent=false,powerTimer=null;
function updatePowerButton(){
  for(const link of document.querySelectorAll('a[href*="/settings"]'))link.hidden=state?.permissions?.role==='guest';
  const button=$('rigPower');
  button.hidden=!remote;
  if(!remote){button.disabled=true;return;}
  button.disabled=!state||state.demo||powerPending!==null||state.rig.tx===true||(!state.rig.online&&state.permissions?.can_transmit===false);
  button.textContent=powerPending!==null?(powerPending?'开机中…':'关机中…'):(state?.rig.online?'关机':'开机');
  button.title='通过 CAT 控制 FT-891 电源；开机需保持直流供电和 USB 连接';
}
$('rigPower').onclick=async()=>{
  if(!remote)return;
  if(!state||powerPending!==null)return;
  const desired=!state.rig.online;
  powerPending=desired;powerSent=false;updatePowerButton();
  try{
    await api('rig/power',{action:desired?'on':'off',remote_start:remote&&desired});
    powerSent=true;
    notify('已发送'+(desired?'开机':'关机')+'指令，等待 CAT 状态更新');
    powerTimer=setTimeout(()=>{
      powerPending=null;powerSent=false;updatePowerButton();
      notify('CAT 尚未确认电源状态，请检查电台、直流供电和 USB 连接');
    },22000);
  }catch(error){powerPending=null;powerSent=false;updatePowerButton();notify(error.message);}
};
let span = Number(localStorage.getItem('radio.span.v2') || 192000);
if (!Number.isFinite(span)||span<1000) span = 192000;
let requestedSpan=span;
$('span').value = String(span);
let step=100,configuredMode=null;
$('tuneStep').value='0';$('tuneMode').value='auto';
const noiseEnabled=localStorage.getItem('radio.noise.enabled');
$('noiseReduction').value=(noiseEnabled??localStorage.getItem('radio.rnnoise'))==='0'?'0':'1';
if(noiseEnabled===null)localStorage.setItem('radio.noise.enabled',$('noiseReduction').value);
$('noiseMode').value=['rnnoise','wiener','emnr','nnr'].includes(localStorage.getItem('radio.noise.mode'))?localStorage.getItem('radio.noise.mode'):'rnnoise';
$('wienerStrength').value=String(Math.max(0,Math.min(100,Number(localStorage.getItem('radio.noise.wienerStrength')||25))));
updateNoiseButton();updateWienerControl();
function updateNoiseButton(mode=state?.receiver.mode){
  const button=$('noiseReduction'),enabled=button.value==='1',algorithm=$('noiseMode').value,bypassed=enabled&&mode==='CW'&&algorithm!=='nnr';
  const name={rnnoise:'RNNoise',wiener:'Wiener',emnr:'WDSP EMNR',nnr:mode==='CW'?'NNR CW':'WDSP NNR'}[algorithm];
  const text=bypassed?`${name} · 旁路`:`${name} · ${enabled?'开':'关'}`;
  if(button.textContent!==text)button.textContent=text;
  button.setAttribute('aria-pressed',String(enabled));
  button.classList.toggle('is-active',enabled);
  button.classList.toggle('is-bypassed',bypassed);
  button.title=bypassed?'CW 模式自动旁路；点击关闭降噪':enabled?'点击关闭降噪':'点击开启降噪';
}
function updateWienerControl(){
  const visible=$('audioSource').value!=='rig'&&$('noiseMode').value==='wiener';
  $('wienerStrengthLabel').hidden=!visible;
  $('wienerStrengthValue').textContent=$('wienerStrength').value+'%';
}
function updateAutomaticLabel(selectId,text){
  const option=$(selectId).options[0];
  // Replacing identical text still mutates the native menu on every state frame.
  if(option.textContent!==text)option.textContent=text;
}
function renderFrequency(frequency){
  const element=$('frequency');
  const raw=frequency?(frequency/1e6).toFixed(6):null;
  const text=raw?(raw.slice(0,-3)+'.'+raw.slice(-3)).padStart(10,'0'):'--.---.---';
  if(element.children.length!==text.length){
    element.replaceChildren(...Array.from(text,()=>document.createElement('span')));
  }
  let place=1;
  for(let i=text.length-1;i>=0;i--){
    const span=element.children[i],character=text[i];
    if(span.textContent!==character)span.textContent=character;
    if(/[0-9]/.test(character)){
      span.className='frequency-digit'+(i===0&&text.length===10&&character==='0'?' leading-zero':'');span.dataset.place=String(place);place*=10;
    }else{span.className='';delete span.dataset.place;}
  }
}
function renderDial(frequency){
  if(!frequency){cancelAnimationFrame(dialAnimation);dialAnimation=0;shownDial=null;renderFrequency(null);return;}
  if(shownDial===null||remote||Math.abs(frequency-shownDial)>25000){
    cancelAnimationFrame(dialAnimation);dialAnimation=0;shownDial=frequency;renderFrequency(frequency);return;
  }
  if(frequency===shownDial)return;
  cancelAnimationFrame(dialAnimation);
  const from=shownDial,to=frequency,started=performance.now(),duration=85;
  const tick=now=>{
    const progress=Math.min(1,(now-started)/duration);
    shownDial=Math.round(from+(to-from)*progress);
    renderFrequency(shownDial);
    if(progress<1)dialAnimation=requestAnimationFrame(tick);
    else{shownDial=to;dialAnimation=0;renderFrequency(to);}
  };
  dialAnimation=requestAnimationFrame(tick);
}
let widthOptionsSignature='',widthMenuOpen=false;
function chooseWidth(width){
  if(Number.isFinite(width)&&width>=50&&width<=20000){
    $('tuneWidth').value=String(width);
    for(const option of $('tuneWidthOptions').children)option.setAttribute('aria-selected',String(Number(option.dataset.width)===width));
  }
}
function refreshDefaults(frequency){
  updateQuickBand(frequency);
  const automaticMode=RadioTuning.defaultMode(frequency);
  const mode=['RTTY','FT8','SSTV'].includes($('tuneMode').value)?'USB':$('tuneMode').value==='auto'?automaticMode:$('tuneMode').value;
  updateAutomaticLabel('tuneMode','自动 · '+automaticMode);
  const linked=Boolean(state?.rig.online);
  const independentWidths={CW:[100,200,300,400,500,600,800,1000,1200,1500,2000],USB:[300,500,1000,1500,1800,2100,2400,2700,3000,3200,3600,4000],LSB:[300,500,1000,1500,1800,2100,2400,2700,3000,3200,3600,4000],AM:[2000,3000,4000,5000,6000,8000,10000,12000,16000],FM:[6000,8000,10000,12000,15000,16000,20000]};
  const values=linked?(state.rig_width_options?.[mode]||[]):independentWidths[mode];
  const signature=JSON.stringify([linked,mode,values]);
  const preferred=['FT8','SSTV'].includes($('tuneMode').value)?3000:configuredMode!==mode?RadioTuning.defaultWidth(mode):Number($('tuneWidth').value);
  if(signature!==widthOptionsSignature){
    widthOptionsSignature=signature;
    closeWidthMenu();
    $('tuneWidthOptions').replaceChildren(...(values||[]).map(value=>{
      const option=document.createElement('button');option.type='button';option.dataset.width=String(value);option.setAttribute('role','option');
      option.textContent=value<1000?value+' Hz':value/1000+' kHz';
      option.onclick=()=>{chooseWidth(value);closeWidthMenu();$('tuneWidth').focus();if($('tuneWidth').reportValidity())applyConfiguration();};
      return option;
    }));
    chooseWidth(preferred);
  }else if(configuredMode!==mode)chooseWidth(preferred);
  configuredMode=mode;
  const automaticStep=RadioTuning.defaultStep(frequency,mode);
  step=Number($('tuneStep').value)||automaticStep;
  updateAutomaticLabel('tuneStep','自动 · '+(automaticStep>=1000?automaticStep/1000+' kHz':automaticStep+' Hz'));
  $('frequency').title='点击输入 MHz；悬停数字滚轮按位调频';
  return {mode,width:Number($('tuneWidth').value)};
}
let spanSignature='';
function visibleSpan(){return Math.min(span,state?.sdr.usable_span||state?.sdr.sample_rate*.85||span);}
function updateSpanOptions(){
  const maximum=state?.sdr.usable_span||Math.floor((state?.sdr.sample_rate||192000)*.85);
  if(spanSignature===String(maximum))return;
  spanSignature=String(maximum);
  span=Math.min(requestedSpan,maximum);
  const values=[3000,6000,12000,24000,48000,96000,192000,384000,512000,640000,768000].filter(n=>n<maximum);
  values.push(maximum);if(span<=maximum&&!values.includes(span))values.push(span);values.sort((a,b)=>a-b);
  $('span').replaceChildren(...values.map(n=>{const option=document.createElement('option');option.value=n;option.textContent=(n/1000).toLocaleString(undefined,{maximumFractionDigits:1})+' kHz'+(n===maximum?' · 全跨度':'');return option;}));
  $('span').value=String(span);$('span').title=`采样率 ${(state?.sdr.sample_rate||192000)/1000} kS/s；有效显示跨度上限 ${maximum/1000} kHz`;
  sendViewport();
}
const palette = Array.from({length: 256}, (_, i) => {
  // Low level to high level: black → blue → cyan → green → yellow → orange → red → white.
  // Nonlinear positions keep the background dark, expand weak signals and compress rare peaks.
  const stops = [[0,[0,0,0]],[.14,[1,2,12]],[.24,[3,12,55]],[.29,[0,45,150]],[.34,[0,190,235]],[.39,[0,210,85]],[.46,[255,225,0]],[.58,[255,125,0]],[.80,[235,20,20]],[1,[255,255,255]]];
  const level=i/255;
  let k=0;while(k<stops.length-2&&level>stops[k+1][0])k++;
  const f=(level-stops[k][0])/(stops[k+1][0]-stops[k][0]);
  return stops[k][1].map((v,j)=>Math.round(v*(1-f)+stops[k+1][1][j]*f));
});
let colorMapping={low:-100,high:-60},mappingNeedsAuto=true;
function percentile(sorted,p){return sorted[Math.min(sorted.length-1,Math.floor((sorted.length-1)*p))];}
function updateWaterfallScale(start,range){
  if(!mappingNeedsAuto||!latest)return colorMapping;
  const bins=latest.bins,latestBase=latest.center-latest.sample_rate/2,profile=[];
  const columns=Math.max(1,Math.round($('spectrum').getBoundingClientRect().width));
  for(let x=0;x<columns;x++){
    const first=Math.floor((start+range*x/columns-latestBase)/latest.sample_rate*bins.length);
    const last=Math.ceil((start+range*(x+1)/columns-latestBase)/latest.sample_rate*bins.length);
    let value=-160;
    for(let i=Math.max(0,first);i<Math.min(bins.length,last);i++)value=Math.max(value,bins[i]);
    if(value>-160)profile.push(value);
  }
  if(!profile.length)return colorMapping;
  profile.sort((a,b)=>a-b);
  const typical=profile.slice(0,Math.max(1,Math.floor(profile.length*.98)));
  const average=typical.reduce((sum,value)=>sum+value,0)/typical.length;
  const low=Math.max(-100,Math.min(-1,Math.round(average-12)));
  // Typical signals occupy the bottom 20%; reserve the remaining height for rare strong signals.
  const high=Math.max(low+1,Math.min(0,Math.round(Math.max(low+(average-low)/.2,percentile(profile,.995)+6))));
  colorMapping={low,high};mappingNeedsAuto=false;updateColorControls();
  return colorMapping;
}
function updateColorControls(){
  const {low,high}=colorMapping;
  const lowThumb=$('colorLowThumb'),highThumb=$('colorHighThumb');
  const lowPercent=low+100,highPercent=high+100;
  const rail=$('colorRange').querySelector('.range-track'),rangeRect=$('colorRange').getBoundingClientRect(),railRect=rail.getBoundingClientRect();
  lowThumb.style.left=`${railRect.left-rangeRect.left+rail.clientWidth*lowPercent/100}px`;
  highThumb.style.left=`${railRect.left-rangeRect.left+rail.clientWidth*highPercent/100}px`;
  lowThumb.setAttribute('aria-valuemin','-100');lowThumb.setAttribute('aria-valuemax',String(high-1));lowThumb.setAttribute('aria-valuenow',String(low));
  highThumb.setAttribute('aria-valuemin',String(low+1));highThumb.setAttribute('aria-valuemax','0');highThumb.setAttribute('aria-valuenow',String(high));
  $('colorLowValue').textContent=`${low} dB`;$('colorHighValue').textContent=`${high} dB`;
  $('rangeFill').style.left=`${lowPercent}%`;$('rangeFill').style.right=`${100-highPercent}%`;
}
updateColorControls();
$('colorAuto').onclick=()=>{colorDrag=null;mappingNeedsAuto=true;draw();};
function notify(text) { $('notice').textContent = text; $('notice').hidden = false; clearTimeout(notify.timer); notify.timer = setTimeout(() => $('notice').hidden = true, 5500); }
async function api(path, body = {}, timeout = 8000) {
  const response = await fetch('/api/' + path, {method:'POST',headers:{'Content-Type':'application/json','X-Receiver-Client':clientId},body:JSON.stringify(body),signal:AbortSignal.timeout(timeout)});
  const result = await response.json();
  if (!response.ok) {const error=new Error(typeof result.detail === 'string' ? result.detail : '请求参数无效');error.status=response.status;throw error;}
  return result;
}
let pttStarted=0,pttClock=null,pttBusy=false,pttReleasePending=false;
let pttHeld=false;
const pttInputs=new Set();
let transmitSwitchOn=false,transmitGeneration=0;
function microphoneIsReady(){return txMicrophone.isReady();}
function selectedTxMode(){const mode=$('tuneMode').value;return mode==='auto'?state?.receiver.mode:mode;}
function txModeReady(){const mode=selectedTxMode();return state?.receiver.mode===(['RTTY','FT8','SSTV'].includes(mode)?'USB':mode);}
function voiceTxMode(){return ['USB','LSB','AM','FM'].includes(selectedTxMode());}
let transmitSwitchMode=null;
const txMicrophone=new RemoteTxAudio(clientId,message=>{if(voiceTxMode()&&!microphoneIsReady()){transmitSwitchOn=false;$('desktopMicrophone').checked=false;}$('microphoneStatus').textContent=message;notify(message);setPtt(false);});
window.RadioFT8?.bind({client:clientId,send:sendFT8Message,enableTransmit:()=>{if(ft8CanEnableTransmit())setTransmitSwitch(true);},disableTransmit:()=>{if(transmitSwitchOn)setTransmitSwitch(false);}});
window.RadioFT8?.setMode(remote&&$('tuneMode').value==='FT8');
async function sendFT8Message(message,audioFrequency,continueSending=()=>true,slotTime=null){
  const allowed=()=>Boolean(continueSending()&&transmitSwitchOn&&$('tuneMode').value==='FT8'&&remote&&state?.owned&&state.receiver.mode==='USB'&&state.transmit_enabled&&state.station_mode==='transceive'&&!state.demo);
  if(!allowed()||state.rig.tx!==false)throw new Error('FT8 发射条件未满足');
  const targetTime=slotTime??Math.ceil((window.RadioServerClock?.now()??Date.now())/15000)*15000;
  const socket=new WebSocket(`${location.protocol==='https:'?'wss':'ws'}://${location.host}${window.StationBase||''}/ws/ft8-tx?client=${clientId}`);
  window.RadioTraffic?.watch(socket);
  let heartbeat=null,watchdog=null;
  try{
    await new Promise((resolve,reject)=>{
      let settled=false;
      const finish=error=>{if(settled)return;settled=true;clearInterval(heartbeat);clearTimeout(watchdog);error?reject(error):resolve();};
      socket.onopen=()=>{
        if(!allowed()){finish(new Error('自动通联已停止'));socket.close();return;}
        socket.send(JSON.stringify({message,audio_frequency:audioFrequency,slot_time:targetTime}));
        heartbeat=setInterval(()=>{
          if(!allowed()){if(socket.readyState===WebSocket.OPEN)socket.send(JSON.stringify({type:'stop'}));finish(new Error('自动通联已停止'));socket.close();return;}
          if(socket.readyState===WebSocket.OPEN)socket.send(JSON.stringify({type:'ping'}));
        },500);
      };
      socket.onmessage=event=>{try{const packet=JSON.parse(event.data);if(packet.type==='transmitting'){pttStarted=Date.now();updatePttControl();}else if(packet.type==='done')finish();else if(packet.type==='error')finish(new Error(packet.message||'FT8 发射失败'));}catch(error){finish(error);}};
      socket.onerror=()=>finish(new Error('FT8 控制连接异常，已停止发射'));
      socket.onclose=()=>finish(new Error('FT8 控制连接已断开，已停止发射'));
      watchdog=setTimeout(()=>finish(new Error('FT8 发送任务未完成，已停止发射')),60000);
    });
  }finally{clearInterval(heartbeat);clearTimeout(watchdog);socket.onclose=null;socket.onerror=null;socket.close();pttStarted=0;updatePttControl();}
}
function focusArmedPtt(){if(document.activeElement===$('desktopMicrophone')&&!$('ptt').disabled)$('ptt').focus({preventScroll:true});}
async function setTransmitSwitch(enabled){
  const generation=++transmitGeneration;transmitSwitchOn=enabled;
  transmitSwitchMode=selectedTxMode();
  $('desktopMicrophone').checked=enabled;
  if(!cwSending)setPtt(false);
  txMicrophone.stop();
  if(!enabled){$('microphoneStatus').textContent='发射已关闭';updatePttControl();window.RadioFT8?.transmitSwitchChanged(false);return;}
  if(!voiceTxMode()){$('microphoneStatus').textContent='发射已开启 · 当前模式无需麦克风';updatePttControl();window.RadioFT8?.transmitSwitchChanged(true);focusArmedPtt();return;}
  $('microphoneStatus').textContent='正在开启麦克风…';updatePttControl();
  try{
    await txMicrophone.warmMicrophone();
    if(generation!==transmitGeneration)return;
    $('microphoneStatus').textContent='发射已开启 · 按住空格或 PTT 上传语音';
  }catch(error){
    if(generation!==transmitGeneration)return;
    transmitSwitchOn=false;$('desktopMicrophone').checked=false;$('microphoneStatus').textContent=error.message;notify(error.message);
  }finally{if(generation===transmitGeneration){updatePttControl();if(transmitSwitchOn)focusArmedPtt();}}
}
function syncTransmitMode(){
  const mode=selectedTxMode();
  if(mode===transmitSwitchMode)return;
  transmitSwitchMode=mode;
  if(transmitSwitchOn)setTransmitSwitch(true);
}
$('desktopMicrophone').onchange=()=>setTransmitSwitch($('desktopMicrophone').checked);
function setTxDrawer(open){
  $('txPanel').classList.toggle('drawer-open',open);
  $('txDrawerToggle').setAttribute('aria-expanded',String(open));
  $('txDrawerHint').textContent=open?'收起 ▾':'展开 ▴';
  if(remote&&phoneLayout.matches){
    setTransmitSwitch(open);
    return;
  }
  if(!open)setPtt(false);
  $('microphoneStatus').textContent=!transmitSwitchOn?'请先开启发射开关':voiceTxMode()?'发射已开启 · 按住空格或 PTT 上传语音':'发射已开启 · 当前模式无需麦克风';
}
$('txDrawerToggle').addEventListener('click',()=>setTxDrawer(!$('txPanel').classList.contains('drawer-open')));
$('powerDrawerToggle').addEventListener('click',()=>{
  const open=$('powerDrawerToggle').getAttribute('aria-expanded')!=='true';
  $('txPanel').classList.toggle('power-open',open);
  $('powerDrawerToggle').setAttribute('aria-expanded',String(open));
  $('powerDrawerHint').textContent=open?'收起 ▾':'展开 ▴';
});
// Reserve the drawer's actual height so the last page controls remain reachable.
new ResizeObserver(()=>{
  const height=remote&&matchMedia('(max-width:600px)').matches?$('txPanel').getBoundingClientRect().height:0;
  document.querySelector('.receiver').style.setProperty('--tx-drawer-space',`${Math.ceil(height)+12}px`);
}).observe($('txPanel'));
document.addEventListener('keydown',event=>{
  if(event.key==='Escape'&&$('txPanel').classList.contains('drawer-open')){
    setTxDrawer(false);$('txDrawerToggle').focus();
  }
});
function renderPttClock(){
  const elapsed=Math.max(0,Math.floor((Date.now()-pttStarted)/1000));
  $('txTimer').textContent=`${String(Math.floor(elapsed/60)).padStart(2,'0')}:${String(elapsed%60).padStart(2,'0')} / 01:00`;
}
function cwPttMode(){return state?.receiver.mode==='CW';}
async function setPtt(active){
  const voice=voiceTxMode(),armedGeneration=transmitGeneration;
  if(!active)pttInputs.clear();
  if(cwSending){if(!active)cwPanel?.stop();return;}
  if(sstvSending){if(!active){sstvCancel=true;stopSstvSidetone();}return;}
  if(rttySending){if(!active)rttyCancel=true;return;}
  if(active&&(!remote||!transmitSwitchOn||!txModeReady()||(voice&&!microphoneIsReady()))){notify('请先开启发射开关'+(voice?'并允许麦克风访问':''));return;}
  pttHeld=active;
  if(!active)window.dispatchEvent(new CustomEvent('ptt-transmit',{detail:false}));
  if(!active)txMicrophone.stop({keepMicrophone:transmitSwitchOn&&voiceTxMode()});
  if(pttBusy){
    if(!active&&!pttReleasePending){pttReleasePending=true;api('rig/ptt',{active:false}).catch(()=>{});}
    return;
  }
  if(!active&&!pttStarted)return;
  pttBusy=true;updatePttControl();
  try{
    if(active){if(voice)await txMicrophone.prepare();if(!pttHeld||!transmitSwitchOn)return;}
    await api('rig/ptt',{active,source:voice?'microphone':'digital',revision:state?.target_revision});
    if(active){pttStarted=Date.now();clearInterval(pttClock);pttClock=setInterval(renderPttClock,250);if(pttHeld&&voice)window.dispatchEvent(new CustomEvent('ptt-transmit',{detail:true}));}
    else{pttStarted=0;clearInterval(pttClock);$('txTimer').textContent='00:00 / 01:00';}
  }catch(error){if(pttHeld)notify(error.message);txMicrophone.stop({keepMicrophone:transmitSwitchOn&&voiceTxMode()});if(voice&&armedGeneration===transmitGeneration&&voiceTxMode()&&!microphoneIsReady()){transmitSwitchOn=false;$('desktopMicrophone').checked=false;}if(active)api('rig/ptt',{active:false}).catch(()=>{});pttStarted=0;clearInterval(pttClock);$('txTimer').textContent='00:00 / 01:00';}
  finally{pttBusy=false;updatePttControl();if(pttReleasePending){pttReleasePending=false;setPtt(false);}}
}
function updatePttControl(){
  const voice=voiceTxMode();
  const allowed=Boolean(state?.station_mode==='transceive'&&state?.transmit_enabled&&state?.owned&&state.rig.online&&!state.demo&&state.rig.tx===false);
  $('ptt').disabled=!pttHeld&&(cwSending||rttySending||sstvSending||['FT8','SSTV'].includes($('tuneMode').value)||pttBusy||!transmitSwitchOn||!txModeReady()||(!allowed&&!pttStarted)||(voice&&!microphoneIsReady()));
  $('ptt').textContent=pttStarted?'正在发射 · 松开结束':pttBusy&&pttHeld?'发射准备中 · 松开取消':'按住发射';
  $('ptt').classList.toggle('transmitting',Boolean(pttHeld||pttStarted||state?.rig.tx===true));
  $('ptt').setAttribute('aria-pressed',String(Boolean(pttHeld||pttStarted)));
  $('txReady').textContent=state?.rig.tx===true?'TX · 正在发射':allowed&&transmitSwitchOn?'RX · 可发射':!state?.transmit_enabled?'TX 配置已关闭':!transmitSwitchOn?'发射开关已关闭':'CAT / 控制权未就绪';
  $('txMessage').textContent=state?.demo?'模拟模式已禁用发射':!state?.transmit_enabled?(state?.permissions?.role==='guest'?'访客没有发射权限，请联系管理员':'请在“配置”页开启发射许可'):!state?.rig.online?'FT-891 离线时不可发射':!state?.owned?'取得远程控制权后可发射':!transmitSwitchOn?'请先开启发射开关':!voice?'按住空格或 PTT 发射，无需麦克风':!isSecureContext?'麦克风发射需要通过 HTTPS 打开控制台':'按住空格或 PTT 上传语音；松开立即回到接收';
  updateRttyControl();
}
function rttyCanTransmit(){return Boolean(remote&&transmitSwitchOn&&$('tuneMode').value==='RTTY'&&!pttBusy&&state?.receiver.mode==='USB'&&state?.station_mode==='transceive'&&state?.transmit_enabled&&state?.owned&&state.rig.online&&!state.demo&&!pttStarted&&!pttHeld&&state.rig.tx===false);}
function ft8CanEnableTransmit(){return Boolean(remote&&$('tuneMode').value==='FT8'&&state?.receiver.mode==='USB'&&state?.owned&&state?.transmit_enabled&&state?.station_mode==='transceive'&&state.rig.online&&!state.demo);}
function updateRttyControl(){
  updateSstvControl();
  const button=$('rttySend');if(!button)return;
  $('rttyPanel').hidden=!remote||$('tuneMode').value!=='RTTY';
  $('rttyMessage').disabled=rttySending;
  $('rttyConfigOpen').disabled=rttySending;
  $('rttyStop').hidden=!rttySending;
  $('rttyStop').disabled=rttyCancel;
  for(const id of ['rttyBaud','rttyShift','rttyMark','rttyReverse'])$(id).disabled=rttySending;
  button.disabled=rttySending||!rttyCanTransmit()||!$('rttyMessage').value.trim();
  cwPanel?.refresh();
  const ft8Mode=remote&&$('tuneMode').value==='FT8';window.RadioFT8?.setMode(ft8Mode);window.RadioFT8?.setEnabled(Boolean(ft8Mode&&transmitSwitchOn&&state?.receiver.mode==='USB'&&state?.owned&&state?.transmit_enabled&&state?.station_mode==='transceive'&&state.rig.online&&!state.demo),Boolean(pttStarted||state?.rig.tx!==false),ft8CanEnableTransmit(),Boolean(pttStarted||(state?.rig.online&&state?.rig.tx===true)));
  $('rttyStatus').textContent=rttySending?'RTTY 正在发射':audio&&$('audioSource').value==='sdr'?'RTTY 解码中':'开始收听后解码';
}
function configureRtty(){rttyDecoder.configure({baud:Number($('rttyBaud').value),mark:Number($('rttyMark').value)||2125,shift:Number($('rttyShift').value),reverse:$('rttyReverse').value==='1'});}
let rttyConfigSaved=null;
const rttyConfigIds=['rttyBaud','rttyMark','rttyShift','rttyReverse'];
$('rttyConfigOpen').onclick=()=>{
  if(rttySending)return;
  rttyConfigSaved=rttyConfigIds.map(id=>$(id).value);
  $('rttyConfigDialog').showModal();
};
$('rttyConfigCancel').onclick=()=>$('rttyConfigDialog').close();
$('rttyConfigDialog').addEventListener('close',()=>{
  if(rttyConfigSaved)rttyConfigIds.forEach((id,index)=>{$(id).value=rttyConfigSaved[index];});
  rttyConfigSaved=null;
});
$('rttyConfigForm').onsubmit=event=>{
  event.preventDefault();
  if(!$('rttyConfigForm').reportValidity())return;
  configureRtty();rttyConfigSaved=null;$('rttyConfigDialog').close();
};
$('rttyMessage').addEventListener('input',updateRttyControl);
$('rttyClear').onclick=()=>{$('rttyReceived').textContent='';rttyDecoder.text='';};
$('rttyCopy').onclick=async()=>{try{await navigator.clipboard.writeText($('rttyReceived').textContent);notify('已复制 RTTY 接收文本');}catch{notify('无法访问剪贴板');}};
$('rttySend').onclick=async()=>{
  if(rttySending||!rttyCanTransmit())return;
  if(!$('rttyMark').reportValidity())return;
  const message=$('rttyMessage').value.trim().toUpperCase();if(!message)return;
  if(!RadioRTTY.supports(message)){notify('RTTY ITA2 仅支持英文字母、数字和部分标点，请修改文本');return;}
  if((message.length*20+22)/Number($('rttyBaud').value)>55){notify('RTTY 文本过长，请分段发送（单次最多约 55 秒）');return;}
  const pcm=RadioRTTY.encode(message,{baud:Number($('rttyBaud').value),shift:Number($('rttyShift').value),mark:Number($('rttyMark').value)||2125,reverse:$('rttyReverse').value==='1'});
  if(pcm.length/48000>55){notify('RTTY 文本过长，请分段发送（单次最多约 55 秒）');return;}
  rttySending=true;rttyCancel=false;updatePttControl();let keyed=false,record=null,completed=false;
  try{
    await txMicrophone.prepare('rtty');
    if(rttyCancel||!rttyCanTransmit())throw new Error('发射条件已改变');
    keyed=true;await api('rig/ptt',{active:true});pttStarted=Date.now();record=addRttyHistory(message,pttStarted);clearInterval(pttClock);pttClock=setInterval(renderPttClock,250);updatePttControl();
    await txMicrophone.sendPcm(pcm,()=>Boolean(!rttyCancel&&$('tuneMode').value==='RTTY'&&state?.receiver.mode==='USB'&&state?.owned&&state?.transmit_enabled&&state.rig.online&&state.station_mode==='transceive'&&!state.demo));
    completed=true;$('rttyMessage').value='';if(record)record.textContent='音频已发送';notify('RTTY 文本发送完成');
  }catch(error){if(record)record.textContent='中断 · '+(error.message||'发射失败');notify(error.message||'RTTY 发射失败');}
  finally{
    if(keyed){try{await api('rig/ptt',{active:false});if(completed&&record)record.textContent='发送结束';}catch(error){if(record)record.textContent='接收状态未确认';notify('停止发射未确认：'+error.message);}}
    txMicrophone.stop({keepMicrophone:true});pttStarted=0;clearInterval(pttClock);$('txTimer').textContent='00:00 / 01:00';rttySending=false;updatePttControl();
  }
};
function addRttyHistory(message,timestamp){
  $('rttyHistoryEmpty').hidden=true;
  const row=document.createElement('div');row.className='rtty-history-entry';
  const heading=document.createElement('div');heading.className='rtty-history-heading';
  const time=document.createElement('time');time.dateTime=new Date(timestamp).toISOString();time.textContent=new Date(timestamp).toLocaleString('zh-CN',{hour12:false});
  const status=document.createElement('span');status.textContent='正在发送';
  const text=document.createElement('pre');text.textContent=message.toUpperCase();
  heading.append(time,status);row.append(heading,text);$('rttyHistory').append(row);
  const entries=$('rttyHistory').querySelectorAll('.rtty-history-entry');if(entries.length>100)entries[0].remove();
  $('rttyHistory').scrollTop=$('rttyHistory').scrollHeight;return status;
}
$('rttyStop').onclick=()=>{rttyCancel=true;$('rttyStop').disabled=true;};
const sstvSidetone=new RadioSSTV.Sidetone(()=>audio);
function stopSstvSidetone(){sstvSidetone.stop();}
function sstvAllowed(){return Boolean(remote&&transmitSwitchOn&&$('tuneMode').value==='SSTV'&&state?.receiver.mode==='USB'&&state?.owned&&state?.transmit_enabled&&state.station_mode==='transceive'&&state.rig.online&&!state.demo);}
let sstvRxSocket=null,sstvRxKey='',sstvRxRetry=0,sstvRxPaused=false;
function updateSstvControl(){
  $('sstvPanel').hidden=$('tuneMode').value!=='SSTV';
  $('sstvSend').disabled=sstvPreparing||sstvSending||!sstvLoaded||!sstvAllowed()||pttBusy||pttStarted||pttHeld||state?.rig.tx!==false;
  $('sstvStop').disabled=!sstvSending||sstvCancel;$('sstvFile').disabled=sstvSending||sstvPreparing;$('sstvMode').disabled=sstvSending||sstvPreparing;$('sstvEdit').disabled=!sstvLoaded||sstvSending||sstvPreparing;
  $('sstvReceive').textContent=sstvRxPaused?'开始接收':'暂停接收';
  syncSstvReceive();
}
function resetSstvReceive(){
  if(sstvRxSocket?.readyState===WebSocket.OPEN)sstvRxSocket.send(JSON.stringify({type:'reset'}));
}
function syncSstvReceive(){
  const selected=$('tuneMode').value==='SSTV';
  const key=selected&&state?.owned&&!sstvRxPaused?$('audioSource').value+':'+$('sstvRxMode').value:'';
  if(key===sstvRxKey&&(sstvRxSocket||performance.now()<sstvRxRetry))return;
  if(sstvRxSocket){const old=sstvRxSocket;sstvRxSocket=null;old.close();}sstvRxKey=key;
  if(!key){if(selected)$('sstvAudioStatus').textContent=sstvRxPaused?'服务端接收已暂停':'请先获取接收控制权';return;}
  const socket=new WebSocket(`${location.protocol==='https:'?'wss':'ws'}://${location.host}${window.StationBase||''}/ws/sstv-rx?client=${encodeURIComponent(clientId)}&source=${encodeURIComponent($('audioSource').value)}&mode=${encodeURIComponent($('sstvRxMode').value)}`);
  sstvRxSocket=socket;window.RadioTraffic?.watch(socket);$('sstvAudioStatus').textContent='正在连接服务端接收器';
  socket.onmessage=event=>{
    if(socket!==sstvRxSocket)return;
    try{
      const packet=JSON.parse(event.data);
      if(packet.type==='start'){
        $('sstvRx').width=packet.width;$('sstvRx').height=packet.height;$('sstvProgress').max=packet.height;$('sstvProgress').value=0;$('sstvSave').disabled=true;
        $('sstvStatus').textContent=packet.name+(packet.manual?' · 手动同步':' · 已识别同步头');
      }else if(packet.type==='line'){
        const raw=atob(packet.pixels),pixels=Uint8ClampedArray.from(raw,c=>c.charCodeAt(0));
        if(pixels.length!==320*4||!Number.isInteger(packet.row)||packet.row<0||packet.row>=$('sstvRx').height)return;
        $('sstvRx').getContext('2d').putImageData(new ImageData(pixels,320,1),0,packet.row);$('sstvProgress').value=packet.row+1;$('sstvSave').disabled=false;
        $('sstvStatus').textContent='正在接收 · '+(packet.row+1)+' / '+$('sstvRx').height+' 行';
      }else if(packet.type==='complete'){$('sstvStatus').textContent=packet.name+' 接收完成';}
      else if(packet.type==='status'){$('sstvAudioStatus').textContent=packet.message+' · '+packet.rms_dbfs+' dBFS';}
      else if(packet.type==='notice'){$('sstvStatus').textContent=packet.message;}
      else if(packet.type==='ready'){$('sstvAudioStatus').textContent='服务端接收已就绪，无需开始收听';}
    }catch{notify('SSTV 接收数据异常');}
  };
  socket.onclose=()=>{if(socket!==sstvRxSocket)return;sstvRxSocket=null;sstvRxRetry=performance.now()+3000;$('sstvAudioStatus').textContent='服务端接收连接已断开，等待重连';};
  socket.onerror=()=>socket.close();
}
$('sstvRxMode').onchange=()=>{sstvRxKey='';syncSstvReceive();};
$('sstvReceive').onclick=()=>{sstvRxPaused=!sstvRxPaused;updateSstvControl();};
let sstvImageGeneration=0,sstvSource=null,sstvPrepared=null,sstvPreparedMode='M2',sstvPreparing=false;
function renderSstvImage(){
  const mode=RadioSSTV.modeInfo($('sstvMode').value),canvas=$('sstvTx');canvas.width=mode.width;canvas.height=mode.height;
  $('sstvSize').textContent=mode.width+' × '+mode.height;
  if(sstvPrepared)canvas.getContext('2d').drawImage(sstvPrepared,0,0,mode.width,mode.height);
}
function cropSstvImage(source,mode,force=false){
  if(!force&&source.width===mode.width&&source.height===mode.height)return Promise.resolve(source);
  return new Promise(resolve=>window.dispatchEvent(new CustomEvent('sstv-crop',{detail:{source,width:mode.width,height:mode.height,name:mode.name,resolve}})));
}
function releaseSstvImage(source,prepared){if(prepared&&prepared!==source)prepared.close();source?.close();}
async function prepareSstvSource(source,{replace=false,force=false}={}){
  const mode=RadioSSTV.modeInfo($('sstvMode').value),generation=++sstvImageGeneration;
  sstvPreparing=true;updateSstvControl();
  try{
    const prepared=await cropSstvImage(source,mode,force);
    if(generation!==sstvImageGeneration){if(replace)releaseSstvImage(source,prepared);else if(prepared&&prepared!==source)prepared.close();return;}
    if(!prepared){if(replace)source.close();$('sstvMode').value=sstvPreparedMode;$('sstvStatus').textContent=sstvLoaded?'已取消调整，保留原待发图片':'已取消图片调整';return;}
    if(replace)releaseSstvImage(sstvSource,sstvPrepared);else if(sstvPrepared&&sstvPrepared!==sstvSource&&sstvPrepared!==prepared)sstvPrepared.close();
    sstvSource=source;sstvPrepared=prepared;sstvPreparedMode=mode.id;sstvLoaded=true;renderSstvImage();$('sstvStatus').textContent='图片已准备好 · '+mode.width+' × '+mode.height;
  }catch{if(replace)source.close();$('sstvMode').value=sstvPreparedMode;notify('无法处理图片，请重试');}
  finally{if(generation===sstvImageGeneration){sstvPreparing=false;updateSstvControl();}}
}
$('sstvMode').onchange=()=>{if(sstvSource)prepareSstvSource(sstvSource);else{sstvPreparedMode=$('sstvMode').value;renderSstvImage();}};
$('sstvEdit').onclick=()=>{if(sstvSource&&!sstvPreparing&&!sstvSending)prepareSstvSource(sstvSource,{force:true});};
$('sstvFile').onchange=async()=>{
  const file=$('sstvFile').files[0];if(!file)return;
  if(file.size>10*1024*1024){notify('请选择 10 MB 以内的图片');$('sstvFile').value='';return;}
  sstvPreparing=true;updateSstvControl();
  try{const bitmap=await createImageBitmap(file);await prepareSstvSource(bitmap,{replace:true});}
  catch{notify('无法读取图片，请选择 PNG、JPEG 或 WebP');}
  finally{sstvPreparing=false;$('sstvFile').value='';updateSstvControl();}
};
$('sstvReset').onclick=()=>{resetSstvReceive();$('sstvRx').getContext('2d').clearRect(0,0,$('sstvRx').width,$('sstvRx').height);$('sstvProgress').value=0;$('sstvSave').disabled=true;$('sstvStatus').textContent='等待 SSTV 信号';};
$('sstvSave').onclick=()=>{const link=document.createElement('a');link.download='sstv-'+Date.now()+'.png';link.href=$('sstvRx').toDataURL('image/png');link.click();};
$('sstvStop').onclick=()=>{sstvCancel=true;stopSstvSidetone();updateSstvControl();};
$('sstvSend').onclick=async()=>{
  if($('sstvSend').disabled)return;
  const mode=RadioSSTV.modeInfo($('sstvMode').value),pixels=$('sstvTx').getContext('2d').getImageData(0,0,mode.width,mode.height).data;
  let raw='';for(let offset=0;offset<pixels.length;offset+=8192)raw+=String.fromCharCode(...pixels.subarray(offset,offset+8192));
  sstvSending=true;sstvCancel=false;updatePttControl();$('sstvStatus').textContent='服务端正在编码 '+mode.name;
  try{
    await new Promise((resolve,reject)=>{
      const socket=new WebSocket(`${location.protocol==='https:'?'wss':'ws'}://${location.host}${window.StationBase||''}/ws/sstv-tx?client=${encodeURIComponent(clientId)}`);
      socket.binaryType='arraybuffer';
      window.RadioTraffic?.watch(socket);let finished=false,stopSent=false;
      const finish=error=>{if(finished)return;finished=true;clearInterval(timer);clearTimeout(watchdog);socket.close();error?reject(error):resolve();};
      const timer=setInterval(()=>{if(socket.readyState!==WebSocket.OPEN)return;const stop=sstvCancel||!sstvAllowed();if(stopSent)return;socket.send(JSON.stringify({type:stop?'stop':'ping',monitor:Boolean(audio)}));if(stop){stopSent=true;sstvCancel=true;}},500);
      const watchdog=setTimeout(()=>finish(new Error('SSTV 发送任务超时')),75000);
      socket.onopen=()=>{if(sstvCancel||!sstvAllowed()){finish(new Error('发射条件已改变'));return;}socket.send(JSON.stringify({mode:mode.id,image:btoa(raw),monitor:Boolean(audio)}));};
      socket.onmessage=event=>{if(event.data instanceof ArrayBuffer){if(!sstvCancel){try{sstvSidetone.feed(event.data);}catch{stopSstvSidetone();}}return;}try{const packet=JSON.parse(event.data);
        if(packet.type==='transmitting'){pttStarted=Date.now();clearInterval(pttClock);pttClock=setInterval(renderPttClock,250);updatePttControl();$('sstvProgress').max=mode.height;$('sstvProgress').value=0;$('sstvStatus').textContent='服务端正在发送 '+mode.name;}
        else if(packet.type==='progress')$('sstvProgress').value=packet.value*mode.height;
        else if(packet.type==='done')finish();else if(packet.type==='error')finish(new Error(packet.message));
      }catch(error){finish(error);}};
      socket.onerror=()=>finish(new Error('SSTV 发射连接异常'));socket.onclose=()=>finish(new Error('SSTV 发射连接已断开'));
    });
    $('sstvProgress').value=mode.height;$('sstvStatus').textContent='图片发送完成';
  }catch(error){$('sstvStatus').textContent=error.message||'SSTV 发送失败';}
  finally{stopSstvSidetone();pttStarted=0;clearInterval(pttClock);sstvSending=false;resetSstvReceive();updatePttControl();}
};
cwPanel=RadioCW.mount({getState:()=>state,getPlayback:()=>connected?audio:null,getAudio:()=>Boolean(audio&&$('audioSource').value==='sdr'&&!state?.muted),api:(path,body)=>api(path,body,path==='rig/cw'?65000:8000),notify,isRemote:remote,clientId,isBusy:()=>Boolean(pttBusy||pttStarted||pttHeld||rttySending||sstvSending),onBusy:value=>{cwSending=value;updatePttControl();}});
configureRtty();updateRttyControl();
const pttButton=$('ptt');
for(const name of ['contextmenu','selectstart','dragstart'])pttButton.addEventListener(name,event=>event.preventDefault());
pttButton.addEventListener('touchstart',event=>event.preventDefault(),{passive:false});
function holdPtt(source,active){
  if(active){
    if(pttInputs.has(source)||pttButton.disabled||!transmitSwitchOn)return;
    const start=pttInputs.size===0;pttInputs.add(source);
    if(start)setPtt(true);
  }else if(pttInputs.delete(source)&&pttInputs.size===0){setPtt(false);}
}
pttButton.addEventListener('pointerdown',event=>{if(pttButton.disabled||event.isPrimary===false)return;event.preventDefault();pttButton.setPointerCapture?.(event.pointerId);holdPtt('pointer',true);});
for(const eventName of ['pointerup','pointercancel','lostpointercapture'])pttButton.addEventListener(eventName,()=>holdPtt('pointer',false));
pttButton.addEventListener('keydown',event=>{if(event.code==='Enter'){event.preventDefault();if(!event.repeat)holdPtt('enter',true);}});
pttButton.addEventListener('keyup',event=>{if(event.code==='Enter'){event.preventDefault();holdPtt('enter',false);}});
document.addEventListener('keydown',event=>{
  if(event.code!=='Space'||event.isComposing||event.ctrlKey||event.altKey||event.metaKey||event.shiftKey)return;
  const target=event.target;
  if(!remote||document.querySelector('dialog[open]')||(target instanceof Element&&target!==pttButton&&target.closest('input,textarea,select,button,a[href],[role="button"],[contenteditable]:not([contenteditable="false"])')))return;
  if(!pttInputs.has('space')&&(pttButton.disabled||!transmitSwitchOn))return;
  event.preventDefault();if(!event.repeat)holdPtt('space',true);
});
document.addEventListener('keyup',event=>{if(event.code==='Space'&&pttInputs.has('space')){event.preventDefault();holdPtt('space',false);}},true);
window.addEventListener('blur',()=>setPtt(false));
window.addEventListener('blur',()=>{if(sstvSending)sstvCancel=true;if(rttySending)rttyCancel=true;});
document.addEventListener('visibilitychange',()=>{if(document.hidden){if(rttySending)rttyCancel=true;setTransmitSwitch(false);$('microphoneStatus').textContent='发射已关闭，请重新开启';}});
let rfPowerBusy=false,rfConfirmation=null,rfConfirmTimer=null,rfPowerMessage='';
function clearRFConfirmation(){if(rfConfirmation)rfPowerMessage='';rfConfirmation=null;clearTimeout(rfConfirmTimer);}
function renderRFPower(){
  const allowed=Boolean(remote&&state?.owned&&state.rig.online&&state.rig.tx===false&&!state.demo&&state.permissions?.can_transmit!==false);
  const maximum=Math.min(state?.rig.mode==='AM'?25:100,state?.permissions?.max_power??100);
  if(rfConfirmation&&(!allowed||state.epoch!==rfConfirmation.epoch||maximum<100))clearRFConfirmation();
  $('rfPower').disabled=!allowed||rfPowerBusy;
  $('rfPower').max=String(maximum);
  const actual=state?.rig.online?state.rig.power_setting:null;
  if(!Number.isInteger(actual)&&!rfPowerBusy&&!rfConfirmation){$('rfPowerValue').textContent='— W';}
  if(!rfPowerBusy&&!rfConfirmation&&!editingRanges.has($('rfPower'))&&document.activeElement!==$('rfPower')&&Number.isInteger(actual)){
    $('rfPower').value=String(Math.min(maximum,actual));$('rfPowerValue').textContent=actual+' W';
  }
  document.querySelectorAll('[data-watts]').forEach(button=>{
    button.disabled=!allowed||rfPowerBusy||Number(button.dataset.watts)>maximum;
    button.classList.toggle('selected',Number(button.dataset.watts)===actual);
    button.setAttribute('aria-pressed',String(Number(button.dataset.watts)===actual));
    button.textContent=button.dataset.watts+'W';
  });
  $('rfPowerStatus').textContent=state&&!state.rig.online?'电台离线':rfPowerMessage||(Number.isInteger(actual)?'电台回读 '+actual+' W':'等待电台功率回读');
}
async function setRFPower(watts){
  if(rfPowerBusy)return;
  const confirmation=watts===100?rfConfirmation?.token:null;
  if(watts!==100)clearRFConfirmation();
  rfPowerBusy=true;rfPowerMessage='正在提交功率设置…';renderRFPower();
  try{
    const result=await api('rig/rf-power',{watts,confirmation});
    if(result.requires_confirmation){
      rfConfirmation={token:result.confirmation,epoch:state?.epoch};
      rfPowerMessage='再点一次确认 100W · 5 秒内有效';
      clearTimeout(rfConfirmTimer);rfConfirmTimer=setTimeout(()=>{clearRFConfirmation();rfPowerMessage='100W 确认已取消';renderRFPower();},5000);
    }else{
      clearRFConfirmation();rfPowerMessage='电台已确认 '+result.watts+' W';
      if(state)state.rig.power_setting=result.watts;
      $('rfPower').value=String(result.watts);$('rfPowerValue').textContent=result.watts+' W';
    }
  }catch(error){clearRFConfirmation();rfPowerMessage=error.message;notify(error.message);}
  finally{rfPowerBusy=false;renderRFPower();}
}
$('rfPower').oninput=()=>{clearRFConfirmation();$('rfPowerValue').textContent=$('rfPower').value+' W';rfPowerMessage='松开滑条后设置';};
$('rfPower').onchange=()=>setRFPower(Number($('rfPower').value));
document.querySelectorAll('[data-watts]').forEach(button=>button.onclick=()=>setRFPower(Number(button.dataset.watts)));
window.addEventListener('blur',()=>{clearRFConfirmation();renderRFPower();});
document.addEventListener('visibilitychange',()=>{if(document.hidden){clearRFConfirmation();renderRFPower();}});
function bandOf(hz) {
  const bands = [[1800000,2000000,'160m'],[3500000,4000000,'80m'],[7000000,7300000,'40m'],[10100000,10150000,'30m'],[14000000,14350000,'20m'],[18068000,18168000,'17m'],[21000000,21450000,'15m'],[24890000,24990000,'12m'],[28000000,29700000,'10m'],[144000000,148000000,'2m'],[60000000,260000000,'VHF']];
  return bands.find(([low, high]) => hz >= low && hz <= high)?.[2] || `${Math.floor(hz/1000000)} MHz`;
}
function updateQuickBand(frequency){
  const select=$('quickBand'),band=bandOf(frequency);
  if(document.activeElement===select)return;
  const option=Array.from(select.options).find(option=>option.value&&option.textContent.split(' · ')[0]===band);
  const value=option?.value||'';
  const text=frequency?'当前 · '+band:'选择波段';
  if(select.options[0].textContent!==text)select.options[0].textContent=text;
  if(select.value!==value)select.value=value;
}
function target() {
  if (!state) return null;
  if (remote) {
    const receiver=state.receiver;
    if(previewFrequency===null)return receiver;
    return {...receiver,frequency:previewFrequency,passband:receiver.passband.map(n=>n+previewFrequency-receiver.frequency)};
  }
  return state.local_receiver||state.receiver;
}
function updateState(next) {
  const old = state;
  if(old&&next.epoch!==old.epoch)cwPanel?.reset();
  // HTTP replies and WebSocket snapshots can arrive out of order.
  if(old&&!acceptEpochReset&&Number.isFinite(next.time)&&next.time<old.time)return;
  if(old?.owned&&!next.owned)autoAcquireStarted=false;
  if(old&&!next.owned&&Boolean(old.rig.online)!==Boolean(next.rig.online)){
    clearTimeout(tuneTimer);desiredTune=null;previewFrequency=null;tuneRevision++;
    configuredMode=null;drag=null;
  }
  if(old&&next.epoch<old.epoch&&!acceptEpochReset)return;
  acceptEpochReset=false;
  canResume = Boolean(next.owned);
  if (!next.owned) leaseHeld = false;
  state = {...next, owned: Boolean(next.owned && leaseHeld)};
  if(old?.owned&&!state.owned&&transmitSwitchOn)setTransmitSwitch(false);
  syncTransmitMode();
  if(state.transmit_trip&&(!old?.transmit_trip||old.transmit_trip.time!==state.transmit_trip.time)){
    notify(state.transmit_trip.reason+'；请在配置页手动重新开启发射许可');
  }
  const waiting=!state.owned&&state.station_mode==='transceive'&&!state.rig.online;
  const receiveOnly=state.station_mode==='receive';
  document.querySelector('.receiver').classList.toggle('receive-only',receiveOnly);
  document.querySelector('.receiver').classList.toggle('station-waiting',waiting);
  if(waiting||old?.station_mode!==state.station_mode){history=[];latest=null;lastRowTime=0;lastFrameTime=0;}
  $('txPanel').hidden=!remote||state.station_mode!=='transceive';
  if(state.station_mode!=='transceive'&&$('txPanel').classList.contains('drawer-open'))setTxDrawer(false);
  if(state.station_mode!=='transceive'&&transmitSwitchOn)setTransmitSwitch(false);
  if(pttStarted&&(state.station_mode!=='transceive'||!state.transmit_enabled||!state.rig.online||!state.owned))setPtt(false);
  if(powerPending!==null&&powerSent&&state.rig.online===powerPending){
    clearTimeout(powerTimer);powerPending=null;powerSent=false;
    notify(state.rig.online?(remote?'FT-891 已在线，机身音量已归零':'FT-891 已在线'):'FT-891 CAT 已离线');
  }
  updatePowerButton();
  renderCatReadback();
  updatePttControl();
  renderRFPower();
  if(!state.owned){previewFrequency=null;desiredTune=null;}
  updateSpanOptions();
  $('demo').hidden = !state.demo;
  if (Array.isArray(state.sdr?.frequency_ranges)) RadioTuning.setRanges(state.sdr.frequency_ranges);
  const sdrBadge = state.sdr?.short_name || state.sdr?.name || 'SDR';
  const sdrName = state.sdr?.name || 'SDR';
  const t = target();
  const linked=!remote&&state.rig.online;
  const sourceLabel=receiveOnly?`${sdrBadge} · SDR 接收`:linked ? `FT-891 · ${state.rig.source}${state.rig.clarifier ? ' · CLAR '+state.rig.clarifier+' Hz' : ''}` : waiting?'FT-891 · 待开机':`${sdrBadge} · 独立接收`;
  $('source').textContent=sourceLabel;$('source').title=sourceLabel;
  const dial = remote&&previewFrequency!==null?t.frequency-(linked?state.rig.clarifier:0):linked?state.rig.frequency:t.frequency;
  const text = dial ? (dial / 1000000).toFixed(6) : '--.------';
  renderDial(t.frequency?dial:null);
  $('frequency').title=remote?'':'频率读数在 CAT 更新之间做短时视觉插值；停下后显示 FT-891 报告值';
  $('band').textContent = t.frequency ? bandOf(t.frequency) : '—';
  $('mode').textContent = remote&&['RTTY','FT8','SSTV'].includes($('tuneMode').value)&&t.mode==='USB'?$('tuneMode').value:t.mode==='UNKNOWN'?'—':t.mode;
  window.RadioFT8?.onFrequency(t.frequency);
  if($('ft8Preset')){const preset=$('ft8Preset');preset.value=[...preset.options].some(option=>Number(option.value)===t.frequency)?String(t.frequency):'';preset.title=preset.selectedOptions[0]?.title||'常用 FT8 频率';$('ft8PresetFrequency').textContent=preset.value?`${(Number(preset.value)/1e6).toFixed(3)} MHz`:'— MHz';}
  $('width').textContent = `${(t.width/1000).toFixed(t.width % 1000 ? 2 : 0)} kHz`;
  $('estimated').hidden = !t.estimated;
  $('rx').textContent = receiveOnly?'RX':state.rig.tx === true ? 'TX' : remote && state.owned ? 'RX' : state.rig.tx === false ? 'RX' : '—';
  $('rx').classList.toggle('tx', !receiveOnly&&state.rig.tx === true);
  $('operation').textContent = remote&&state.owned ? (state.sync?.confirmed?'电台已同步':'SDR 主控 · 待同步') : !remote&&state.control_busy?'远程接收中':linked?'跟随电台':'等待控制';
  $('operation').title=state.sync?.error||'';
  $('catStatus').classList.toggle('ok', state.rig.online);
  $('sdrStatus').textContent = `● ${sdrBadge}`;
  $('sdrStatus').classList.toggle('ok', state.sdr.online);
  $('catStatus').title = state.rig.error;
  $('sdrStatus').title = state.sdr.error || sdrName;
  $('passbandLabel').textContent = `接收带宽 ${(t.width/1000).toFixed(2)} kHz${t.estimated ? ' · 估算' : ''}`;
  if (wasIndependent !== null && wasIndependent !== state.independent) { history=[]; latest=null; lastFrameTime=0; }
  wasIndependent = state.independent;
  const band = bandOf(t.frequency);
  if (lastBand !== null && band !== lastBand) { history=[]; latest=null;mappingNeedsAuto=true; }
  lastBand = band;
  if (remote) {
    for(const id of ['quickBand','tuneStep','tuneMode'])$(id).disabled=!connected||!state.owned||waiting;
    if(linked&&!desiredTune&&!tuneInFlight&&!drag&&$('tuneMode').value!=='auto'&&document.activeElement!==$('tuneMode')){
      if(['LSB','USB','CW','AM','FM'].includes(t.mode)&&$('tuneMode').value!==t.mode&&!(['RTTY','FT8','SSTV'].includes($('tuneMode').value)&&t.mode==='USB')){$('tuneMode').value=t.mode;configuredMode=null;}
    }
    if (!old?.owned && state.owned) {
      $('tuneFrequency').value = (state.receiver.frequency/1e6).toFixed(6);
      // Restore the active target instead of leaving the refresh-time Auto
      // default armed: a frequency-only gesture must preserve CW/mode.
      if(['LSB','USB','CW','AM','FM'].includes(state.receiver.mode)){
        if(!(['RTTY','FT8','SSTV'].includes($('tuneMode').value)&&state.receiver.mode==='USB'))$('tuneMode').value=state.receiver.mode;
      }
      configuredMode=null;
    }
    refreshDefaults(t.frequency);
    if(!old?.owned&&state.owned){chooseWidth(t.width);syncTransmitMode();}
    if(linked&&!desiredTune&&!tuneInFlight&&!drag&&document.activeElement!==$('tuneWidth')&&!widthMenuOpen)chooseWidth(t.width);
    $('tuneWidth').disabled=!connected||!state.owned||waiting;
    $('widthDropdownToggle').disabled=$('tuneWidth').disabled;
    if($('tuneWidth').disabled)closeWidthMenu();
    $('tuneWidth').title='输入 50–20000 Hz，或选择推荐档位；电台不支持的带宽仅用于 SDR 解调';
    updateNoiseButton(t.mode);
    $('frequency').classList.toggle('tunable',state.owned);
    $('frequency').tabIndex=state.owned?0:-1;
    $('frequency').setAttribute('role',state.owned?'button':'text');
    $('frequency').title=state.owned?'点击输入 MHz；悬停数字滚轮按位调频':'';
    if(!state.owned&&!$('frequencyEdit').hidden)finishFrequencyEdit(false);
    if ((!state.owned||waiting) && (audio||audioStarting)) stopAudio();
    renderAudioSources();
    // Audio reset messages are ordered with PCM on the audio socket itself.
    // Spectrum/HTTP state can arrive late and must not erase newer audio.
  }
  window.dispatchEvent(new CustomEvent('radio-state',{detail:state}));
  updateOverlay(); draw();
}
function renderCatReadback(){
  const card=$('catReadback'),rig=state?.rig;
  card.hidden=!remote||state?.station_mode!=='transceive';
  const online=Boolean(connected&&rig?.online);
  $('catReadbackStatus').textContent=online?'已连接':'待连接';
  $('catReadbackStatus').classList.toggle('online',online);
  const frequency=online&&rig.frequency>0?(rig.frequency/1e6).toFixed(6):null;
  const frequencyText=frequency?(frequency.slice(0,-3)+'.'+frequency.slice(-3)).padStart(10,'0'):'--.---.---';
  const frequencyLabel=$('catReadbackFrequency');
  if(frequencyLabel.textContent!==frequencyText){
    const leading=document.createElement('span');leading.textContent=frequencyText[0];
    if(frequencyText[0]==='0')leading.className='leading-zero';
    frequencyLabel.replaceChildren(leading,document.createTextNode(frequencyText.slice(1)));
  }
  $('catReadbackMode').textContent=online&&rig.mode!=='UNKNOWN'?rig.mode:'—';
  $('catReadbackWidth').textContent=online&&rig.width>0?`${rig.estimated?'≈ ':''}${rig.width} Hz`:'— Hz';
  $('catReadbackWidth').title=online&&rig.estimated?'估算带宽，尚未获得有效 CAT 带宽回读':'';
  for(const [feature,id] of [['ipo','rigIpoToggle'],['att','rigAttToggle']]){
    const value=online?rig[feature+'_enabled']:null,known=typeof value==='boolean',button=$(id);
    button.disabled=frontendBusy||!known||!state?.owned||rig?.tx!==false||state?.demo;
    button.textContent=feature.toUpperCase();
    button.setAttribute('aria-pressed',String(known&&value));
    button.classList.toggle('is-active',Boolean(known&&value));
    const feedback=$(id+'Feedback');
    feedback.textContent='CAT '+(known?(value?'开':'关'):'—');
    feedback.classList.toggle('cat-on',known&&value);
    feedback.classList.toggle('cat-pending',frontendPending===feature);
    feedback.classList.toggle('cat-error',frontendErrors[feature]);
    feedback.title=frontendPending===feature?'等待 CAT 回读':frontendErrors[feature]?'设置失败，请重试':known?'电台 CAT 实际状态':'等待 CAT 回读';
  }
}
async function setRigFrontend(feature){
  if(frontendBusy||typeof state?.rig[feature+'_enabled']!=='boolean')return;
  const enabled=!state.rig[feature+'_enabled'];
  frontendErrors[feature]=false;
  frontendBusy=true;frontendPending=feature;renderCatReadback();
  try{updateState(await api('rig/frontend',{feature,enabled}));}
  catch(error){frontendErrors[feature]=true;notify(error.message);}
  finally{frontendBusy=false;frontendPending=null;renderCatReadback();}
}
$('rigIpoToggle').onclick=()=>setRigFrontend('ipo');
$('rigAttToggle').onclick=()=>setRigFrontend('att');
function updateOverlay() {
  renderCatReadback();
  let title='', detail='';
  const canTakeOver=Boolean(remote&&state&&!state.owned&&state.control_busy);
  const sdrName=state?.sdr?.name||'SDR';
  if (!connected) { title='连接已断开'; detail='正在自动重连后台'; }
  else if(!state?.owned&&state?.station_mode==='transceive'&&!state.rig.online){title='等待 FT-891 开机';detail='收发模式 · 电台在线后显示频谱和瀑布';}
  else if (canTakeOver) { title='接收会话正在使用'; detail=`其他会话正在使用 ${sdrName} · ${Math.ceil(state.lease_remaining)} 秒后自动释放`; }
  else if (remote && !state?.owned && acquireInFlight) { title='正在启动独立接收'; detail='正在获取接收控制权'; }
  else if (remote && !state?.owned && !state?.ready) { title='正在准备独立接收'; detail='请稍候'; }
  else if (!state?.sdr.online) { title=`${sdrName} 尚未连接`; detail=state?.sdr.error || '等待设备'; }
  else if (!remote && !state?.ready) { title='等待接收'; detail=state?.rig.error || '可远程开启独立接收'; }
  else if (state?.sdr.error) { title='接收机状态'; detail=state.sdr.error; }
  else if (!remote&&state?.control_busy&&latest&&Math.abs(latest.center-state.local_receiver.frequency)>latest.sample_rate*.425) { title='SDR 正由远程控制'; detail='本地继续显示电台实际状态，当前频点不在 SDR 采样范围内'; }
  else if (!latest || Date.now()-lastFrameTime > 4000) { title='等待频谱数据'; detail='正在调谐或等待采集'; }
  $('plotOverlay').hidden = !title; $('overlayTitle').textContent=title;
  $('overlayDetail').textContent=detail+(history.length && title ? ` · 最后数据 ${new Date(history[0].time*1000).toLocaleTimeString()}` : '');
  $('overlayAction').hidden=!canTakeOver||(!remote&&state?.station_mode==='transceive'&&!state.rig.online);
  $('overlayAction').disabled=acquireInFlight;
  $('overlayAction').textContent=acquireInFlight?'正在接管…':'接管并开始接收';
}
function pingConnection(){
  if(!connected||!ws||ws.readyState!==WebSocket.OPEN)return;
  if(latencyPending&&performance.now()-latencyPending.started<10000)return;
  if(latencyPending)$('latency').textContent='延迟超时';
  const id=String(++latencySequence);latencyPending={id,started:performance.now(),socket:ws};
  ws.send(JSON.stringify({type:'ping',id}));
}
setInterval(pingConnection,5000);
function connect() {
  clearTimeout(reconnect);
  ws = new WebSocket(`${location.protocol==='https:'?'wss':'ws'}://${location.host}${window.StationBase||''}/ws/spectrum?view=${remote?'remote':'panel'}&client=${clientId}&span=${visibleSpan()}&binary=1`);
  window.RadioTraffic?.watch(ws);
  ws.binaryType='arraybuffer';
ws.onopen=()=>{connected=true;acceptEpochReset=true;pingConnection();sendViewport();$('connection').textContent='实时连接';$('connection').classList.add('online');};
  ws.onmessage=({data})=>{
    let message;
    try{message=typeof data==='string'?JSON.parse(data):RadioStream.decodeSpectrum(data);}catch(error){notify(error.message);return;}
    if(message.type==='pong'){
      if(latencyPending&&latencyPending.socket===ws&&message.id===latencyPending.id){$('latency').textContent=Math.round(performance.now()-latencyPending.started)+' ms';latencyPending=null;}
      return;
    }
    if(message.type==='state') {
      updateState(message);
      if(remote&&!message.owned&&!message.control_busy&&!autoAcquireStarted){
        autoAcquireStarted=true;
        acquireReceiver(false).catch(error=>{
          if(error.status!==409)notify(error.message);
          setTimeout(()=>{autoAcquireStarted=false;},2000);
          updateOverlay();
        });
      }
    }
    else {
      if (!state || message.epoch!==state.epoch) return;
      latest=message;lastFrameTime=Date.now();
      window.dispatchEvent(new CustomEvent('radio-spectrum',{detail:message}));
      if(message.time-lastRowTime>=(ft8FixedScope() ? .04 : .095)){
        // Keep enough actual rows to reach the bottom, including tall viewports.
        const capacity=Math.max(300,Math.ceil($('waterfall').getBoundingClientRect().height));
        history.unshift(message);history.length=Math.min(history.length,capacity);lastRowTime=message.time;
      }
      $('historyTime').textContent=`${history.length ? Math.round(message.time-history.at(-1).time) : 0}s 历史`;
      updateOverlay();draw();
    }
  };
ws.onclose=event=>{closeWidthMenu();connected=false;cwPanel?.monitor?.();latencyPending=null;$('latency').textContent='— ms';for(const id of ['quickBand','tuneStep','tuneMode','tuneWidth','widthDropdownToggle'])$(id).disabled=true;$('connection').textContent='重连中';$('connection').classList.remove('online');updateOverlay();if(remote&&event.code===1008)window.StationAuth?.check();reconnect=setTimeout(connect,2000);};
  ws.onerror=()=>ws.close();
}
function setupCanvas(id) {
  const canvas=$(id),dpr=Math.min(window.devicePixelRatio||1,2),rect=canvas.getBoundingClientRect();
  const w=Math.max(1,Math.round(rect.width)),h=Math.max(1,Math.round(rect.height));
  if(canvas.width!==Math.round(w*dpr)||canvas.height!==Math.round(h*dpr)){canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);}
  const ctx=canvas.getContext('2d');ctx.setTransform(dpr,0,0,dpr,0,0);return {ctx,w,h};
}
function shade(ctx,w,h,start,range,receiver) {
  const position=frequency=>(frequency-start)/range*w;
  const carrier=position(receiver.frequency);
  if(receiver.passband){
    let [low,high]=receiver.passband;
    // Join the SSB overlay to the carrier; the DSP's low-cut stays unchanged.
    if(receiver.mode==='USB')low=receiver.frequency;
    if(receiver.mode==='LSB')high=receiver.frequency;
    const x1=position(low),x2=position(high);
    ctx.fillStyle='rgba(225,244,248,0.13)';ctx.fillRect(x1,0,Math.max(0,x2-x1),h);
    ctx.strokeStyle='rgba(225,244,248,0.47)';ctx.lineWidth=1;
    const edges=receiver.mode==='USB'?[x2]:receiver.mode==='LSB'?[x1]:[x1,x2];
    for(const x of edges){ctx.beginPath();ctx.moveTo(x,0);ctx.lineTo(x,h);ctx.stroke();}
  }
  // Both canvases use this same coordinate for the frequency and shade edge.
  ctx.strokeStyle='#edbd72a0';ctx.lineWidth=1;ctx.setLineDash([3,4]);
  ctx.beginPath();ctx.moveTo(carrier,0);ctx.lineTo(carrier,h);ctx.stroke();ctx.setLineDash([]);
}
function draw() {
  if(draw.pending)return;
  draw.pending=requestAnimationFrame(()=>{draw.pending=null;paint();});
}
function paint() {
  const t=target();if(!t)return;
  const ft8Scope=remote&&$('tuneMode').value==='FT8'&&$('ft8Scope').value==='ft8';const range=ft8Scope?3000:visibleSpan(),start=ft8Scope?t.frequency:t.frequency-range/2;
  updateWaterfallScale(start,range);
  [...$('axis').children].forEach((el,i)=>el.textContent=((start+range*i/4)/1e6).toFixed(4));
  const floor=colorMapping.low,ceiling=colorMapping.high;
  const {ctx,w,h}=setupCanvas('spectrum');ctx.clearRect(0,0,w,h);
  ctx.strokeStyle='#1c2a38';ctx.lineWidth=1;ctx.font='9px monospace';ctx.fillStyle='#637b90';
  for(let i=0;i<4;i++){const y=8+(h-14)*i/3;ctx.beginPath();ctx.moveTo(0,y);ctx.lineTo(w,y);ctx.stroke();ctx.fillText(`${Math.round(ceiling-(ceiling-floor)*i/3)}`,5,y+11);}
  for(let i=1;i<8;i++){ctx.beginPath();ctx.moveTo(w*i/8,0);ctx.lineTo(w*i/8,h);ctx.stroke();}
  if(latest){
    const base=latest.center-latest.sample_rate/2,bins=latest.bins,points=[];
    for(let x=0;x<w;x++){
      const lo=Math.floor((start+range*x/w-base)/latest.sample_rate*bins.length),hi=Math.ceil((start+range*(x+1)/w-base)/latest.sample_rate*bins.length);
      let value=floor;for(let j=Math.max(0,lo);j<Math.min(bins.length,hi);j++)value=Math.max(value,bins[j]);
      points.push([x,Math.max(0,Math.min(h,(ceiling-value)/(ceiling-floor)*h))]);
    }
    const gradient=ctx.createLinearGradient(0,0,0,h);gradient.addColorStop(0,'#63d9d14a');gradient.addColorStop(1,'#63d9d105');
    ctx.beginPath();ctx.moveTo(0,h);for(const [x,y] of points)ctx.lineTo(x,y);ctx.lineTo(w,h);ctx.closePath();ctx.fillStyle=gradient;ctx.fill();
    ctx.beginPath();points.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y));ctx.strokeStyle='#80e9dc';ctx.lineWidth=1.2;ctx.stroke();
  }
  if(!ft8Scope)shade(ctx,w,h,start,range,t);else drawFT8Channel(ctx,w,h);
  const wf=setupCanvas('waterfall');wf.ctx.clearRect(0,0,wf.w,wf.h);
  if(ft8Scope){
    const renderer=draw.ft8Waterfall||(draw.ft8Waterfall=new RadioWaterfallRaster());
    const raster=renderer.render(history,Math.min(384,wf.w),wf.h,start,range,colorMapping.low,colorMapping.high,palette);
    wf.ctx.imageSmoothingEnabled=false;wf.ctx.drawImage(raster,0,0,wf.w,wf.h);
  }else{
  const colorScale=colorMapping,colorRange=Math.max(1,colorScale.high-colorScale.low);
  const rows=Math.min(history.length,wf.h);
  // Historical rows carry their own RF range: retuning reprojects rather than relabels pixels.
  const image=wf.ctx.createImageData(wf.w,Math.max(1,rows));
  for(let y=0;y<rows;y++){
    const row=history[y],base=row.center-row.sample_rate/2;
    for(let x=0;x<wf.w;x++){
      const first=Math.max(0,Math.floor((start+range*x/wf.w-base)/row.sample_rate*row.bins.length));
      const last=Math.min(row.bins.length,Math.ceil((start+range*(x+1)/wf.w-base)/row.sample_rate*row.bins.length));
      const p=(y*wf.w+x)*4;
      if(first<last){let peak=-180;for(let i=first;i<last;i++)peak=Math.max(peak,row.bins[i]);const level=Math.max(0,Math.min(1,(peak-colorScale.low)/colorRange));const c=palette[Math.round(level*255)];image.data[p]=c[0];image.data[p+1]=c[1];image.data[p+2]=c[2];image.data[p+3]=255;}
    }
  }
  if(rows){const scratch=draw.scratch||(draw.scratch=document.createElement('canvas'));scratch.width=wf.w;scratch.height=rows;scratch.getContext('2d').putImageData(image,0,0);wf.ctx.imageSmoothingEnabled=false;wf.ctx.drawImage(scratch,0,0,wf.w,rows);}
  }
  if(!ft8Scope)shade(wf.ctx,wf.w,wf.h,start,range,t);else drawFT8Channel(wf.ctx,wf.w,wf.h);
}
let ft8HoverFrequency=null;
function ft8PointerFrequency(canvas,event){
  const rect=canvas.getBoundingClientRect();
  return Math.max(200,Math.min(2950,Math.round((event.clientX-rect.left)/Math.max(1,rect.width)*3000)));
}
function drawFT8Channel(ctx,w,h){
  if(ft8HoverFrequency===null)return;
  // The encoder frequency is tone 0; eight FT8 tones occupy about 50 Hz.
  const left=ft8HoverFrequency/3000*w,width=50/3000*w;
  ctx.save();ctx.fillStyle='rgba(113,232,211,.22)';ctx.fillRect(left,0,width,h);
  ctx.strokeStyle='#71e8d3';ctx.lineWidth=1;ctx.strokeRect(left+.5,.5,Math.max(1,width),h-1);
  ctx.font='10px ui-monospace,monospace';const label=`${ft8HoverFrequency} Hz`,size=ctx.measureText(label).width;
  const x=Math.max(3,Math.min(w-size-7,left+width+4));ctx.fillStyle='#09121be6';ctx.fillRect(x-2,3,size+6,17);ctx.fillStyle='#a2fff0';ctx.fillText(label,x,15);ctx.restore();
}
for(const canvas of [$('spectrum'),$('waterfall')]){
  canvas.addEventListener('pointermove',event=>{if(!ft8FixedScope())return;ft8HoverFrequency=ft8PointerFrequency(canvas,event);draw();});
  canvas.addEventListener('pointerleave',()=>{if(ft8HoverFrequency!==null){ft8HoverFrequency=null;draw();}});
  canvas.addEventListener('dblclick',event=>{if(!ft8FixedScope())return;event.preventDefault();const input=$('ft8AudioFrequency');input.value=String(ft8PointerFrequency(canvas,event));input.dispatchEvent(new Event('change',{bubbles:true}));draw();});
}
function ft8FixedScope(){return remote&&$('tuneMode').value==='FT8'&&$('ft8Scope').value==='ft8';}
function sendViewport(){if(ws?.readyState===WebSocket.OPEN){const local=ft8FixedScope();ws.send(JSON.stringify({span:local?3000:visibleSpan(),offset:local?1500:0,high_resolution:local}));}}
$('ft8Scope').onclick=()=>{const button=$('ft8Scope'),local=button.value!=='ft8';button.value=local?'ft8':'global';button.setAttribute('aria-pressed',String(local));button.title=local?'点击切换到全局频谱':'点击切换到 FT8 频谱';sendViewport();draw();};
$('span').onchange=()=>{span=Number($('span').value);requestedSpan=span;localStorage.setItem('radio.span.v2',span);sendViewport();draw();};
function setColorBound(bound,value){
  if(bound==='low')colorMapping.low=Math.max(-100,Math.min(Math.round(value),colorMapping.high-1));
  else colorMapping.high=Math.min(0,Math.max(Math.round(value),colorMapping.low+1));
  mappingNeedsAuto=false;updateColorControls();draw();
}
let colorDrag=null;
$('colorRange').addEventListener('pointerdown',event=>{
  const thumb=event.target.closest('.range-thumb');if(!thumb)return;
  event.preventDefault();colorDrag=thumb.dataset.bound;thumb.setPointerCapture(event.pointerId);
});
$('colorRange').addEventListener('pointermove',event=>{
  if(!colorDrag)return;
  const rect=$('colorRange').querySelector('.range-track').getBoundingClientRect();
  const value=-100+Math.max(0,Math.min(1,(event.clientX-rect.left)/rect.width))*100;
  setColorBound(colorDrag,value);
});
for(const type of ['pointerup','pointercancel'])$('colorRange').addEventListener(type,()=>{colorDrag=null;});
for(const thumb of [$('colorLowThumb'),$('colorHighThumb')])thumb.addEventListener('keydown',event=>{
  const bound=thumb.dataset.bound,current=bound==='low'?colorMapping.low:colorMapping.high;
  const minimum=bound==='low'?-100:colorMapping.low+1,maximum=bound==='low'?colorMapping.high-1:0;
  let value=current;
  if(event.key==='ArrowLeft'||event.key==='ArrowDown')value--;
  else if(event.key==='ArrowRight'||event.key==='ArrowUp')value++;
  else if(event.key==='Home')value=minimum;
  else if(event.key==='End')value=maximum;
  else return;
  event.preventDefault();setColorBound(bound,value);
});
$('fullscreen').onclick=()=>{if(document.fullscreenElement)document.exitFullscreen();else document.documentElement.requestFullscreen().catch(()=>notify('浏览器未允许全屏'));};
new ResizeObserver(()=>{updateColorControls();draw();}).observe(document.querySelector('.visuals'));
async function acquireReceiver(force=false){
  if(acquireInFlight)return;
  acquireInFlight=true;updateOverlay();
  try{
    const next=await api('receiver/acquire',{force});
    await api('receiver/heartbeat');
    leaseHeld=true;updateState(next);
    // Acquiring control must not silently retune an already running radio.
  }finally{acquireInFlight=false;updateOverlay();}
}
$('overlayAction').onclick=()=>acquireReceiver(true).catch(error=>{notify(error.message);updateOverlay();});
window.addEventListener('favorite-tune',({detail})=>{
  if(!connected||!state?.owned||!RadioTuning.validFrequency(detail.frequency)||!['USB','LSB','CW','AM','FM'].includes(detail.mode))return;
  $('tuneMode').value=detail.mode;configuredMode=null;refreshDefaults(detail.frequency);
  chooseWidth(detail.width);queueTune(detail.frequency);
});
function applyConfiguration(){if(state?.owned)queueTune(previewFrequency??state.receiver.frequency);}
$('quickBand').onchange=()=>{
  const frequency=Number($('quickBand').value);
  if(!frequency||!state?.owned)return;
  $('tuneMode').value='auto';$('tuneStep').value='0';configuredMode=null;
  queueTune(frequency);
};
$('ft8Preset').onchange=()=>{
  const frequency=Number($('ft8Preset').value);$('ft8Preset').title=$('ft8Preset').selectedOptions[0]?.title||'常用 FT8 频率';$('ft8PresetFrequency').textContent=frequency?`${(frequency/1e6).toFixed(3)} MHz`:'— MHz';
  if(!frequency||!remote||!state?.owned)return;
  $('tuneMode').value='FT8';configuredMode=null;syncTransmitMode();updatePttControl();
  window.RadioFT8?.setMode(true);sendViewport();queueTune(frequency);
};
$('tuneMode').onchange=()=>{configuredMode=null;rttyDecoder.reset();resetSstvReceive();cwPanel?.reset();if(cwSending)cwPanel.stop();syncTransmitMode();updatePttControl();window.RadioFT8?.setMode(remote&&$('tuneMode').value==='FT8');sendViewport();applyConfiguration();};
$('tuneMode').addEventListener('ft8-refresh',updatePttControl);
$('tuneStep').onchange=()=>{
  if(!state?.owned)return;
  const frequency=previewFrequency??state.receiver.frequency;
  refreshDefaults(frequency);
  queueTune(RadioTuning.aligned(frequency,step));
};
$('tuneWidth').onchange=()=>{if($('tuneWidth').reportValidity())applyConfiguration();};
function closeWidthMenu(){
  widthMenuOpen=false;$('tuneWidthOptions').hidden=true;$('widthDropdownToggle').setAttribute('aria-expanded','false');
}
function openWidthMenu(){
  if($('tuneWidth').disabled)return;
  const menu=$('tuneWidthOptions'),rect=$('tuneWidth').parentElement.getBoundingClientRect();
  const below=innerHeight-rect.bottom-12,above=rect.top-12;
  const height=Math.min(240,Math.max(below,above));
  menu.style.width=rect.width+'px';menu.style.left=Math.max(8,Math.min(rect.left,innerWidth-rect.width-8))+'px';
  menu.style.maxHeight=Math.max(40,height)+'px';
  menu.style.top=below>=Math.min(240,above)?rect.bottom+6+'px':'auto';
  menu.style.bottom=below>=Math.min(240,above)?'auto':innerHeight-rect.top+6+'px';
  widthMenuOpen=true;menu.hidden=false;$('widthDropdownToggle').setAttribute('aria-expanded','true');
  for(const option of menu.children)option.setAttribute('aria-selected',String(Number(option.dataset.width)===Number($('tuneWidth').value)));
  const selected=menu.querySelector('[aria-selected="true"]')||menu.firstElementChild;
  selected?.focus({preventScroll:true});
  if(selected)menu.scrollTop=Math.max(0,selected.offsetTop-menu.clientHeight/2+selected.offsetHeight/2);
}
// Render outside scrolling cards so the expanded list is never clipped.
document.body.appendChild($('tuneWidthOptions'));
$('widthDropdownToggle').onclick=()=>widthMenuOpen?closeWidthMenu():openWidthMenu();
$('tuneWidth').addEventListener('keydown',event=>{
  if(event.key==='ArrowDown'){event.preventDefault();openWidthMenu();}
  else if(event.key==='Escape')closeWidthMenu();
});
$('tuneWidthOptions').addEventListener('keydown',event=>{
  const options=Array.from($('tuneWidthOptions').children),index=options.indexOf(document.activeElement);
  if(['ArrowDown','ArrowUp','Home','End'].includes(event.key)){
    event.preventDefault();let next=event.key==='Home'?0:event.key==='End'?options.length-1:Math.max(0,Math.min(options.length-1,index+(event.key==='ArrowDown'?1:-1)));
    options[next]?.focus();
  }else if(event.key==='Escape'){event.preventDefault();closeWidthMenu();$('widthDropdownToggle').focus();}
  else if(event.key==='Tab')closeWidthMenu();
});
document.addEventListener('pointerdown',event=>{
  if(widthMenuOpen&&!$('tuneWidthOptions').contains(event.target)&&!$('tuneWidth').parentElement.contains(event.target))closeWidthMenu();
});
document.addEventListener('focusin',event=>{
  if(widthMenuOpen&&!$('tuneWidthOptions').contains(event.target)&&!$('tuneWidth').parentElement.contains(event.target))closeWidthMenu();
});
addEventListener('resize',closeWidthMenu);
document.addEventListener('scroll',event=>{if(widthMenuOpen&&!$('tuneWidthOptions').contains(event.target))closeWidthMenu();},true);

$('tuneForm').onsubmit=e=>{e.preventDefault();applyConfiguration();};
function queueTune(frequency){
  if(!remote||!state?.owned||!leaseHeld)return;
  if(!RadioTuning.validFrequency(frequency)){notify('频率范围：0.009–31 MHz 或 60–260 MHz');return;}
  const {mode,width}=refreshDefaults(frequency);
  if(!$('tuneWidth').checkValidity())return;
  desiredTune={frequency,mode,width};previewFrequency=frequency;tuneRevision++;
  $('tuneFrequency').value=(frequency/1e6).toFixed(6);
  renderFrequency(frequency);draw();
  clearTimeout(tuneTimer);tuneTimer=setTimeout(flushTune,100);
}
async function flushTune(){
  if(tuneInFlight||!desiredTune||!leaseHeld)return;
  const request=desiredTune,revision=tuneRevision;desiredTune=null;tuneInFlight=true;
  try{updateState(await api('receiver/tune',request));}
  catch(error){desiredTune=null;notify(error.message);}
  finally{tuneInFlight=false;if(desiredTune)flushTune();else if(!drag&&revision===tuneRevision){previewFrequency=null;if(state)updateState(state);}}
}
function beginFrequencyEdit(){
  if(!remote||!state?.owned)return;
  $('frequencyEdit').value=((previewFrequency??state.receiver.frequency)/1e6).toFixed(6);
  $('frequency').hidden=true;$('frequencyEdit').hidden=false;$('frequencyEdit').focus();$('frequencyEdit').select();
}
function finishFrequencyEdit(commit){
  if($('frequencyEdit').hidden)return;
  const text=$('frequencyEdit').value;$('frequencyEdit').hidden=true;$('frequency').hidden=false;
  if(commit){try{queueTune(RadioTuning.parseMHz(text));}catch(error){notify(error.message);}}
}
$('frequency').onclick=beginFrequencyEdit;
$('frequency').onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();beginFrequencyEdit();}};
$('frequencyEdit').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();finishFrequencyEdit(true);}else if(e.key==='Escape'){e.preventDefault();finishFrequencyEdit(false);}};
$('frequencyEdit').onblur=()=>finishFrequencyEdit(true);
$('frequency').addEventListener('wheel',e=>{
  if(!remote||!state?.owned||!e.deltaY)return;
  e.preventDefault();
  const digit=e.target.closest('.frequency-digit');
  if(!digit||!$('frequency').contains(digit))return;
  const place=Number(digit.dataset.place);
  queueTune(RadioTuning.stepped(previewFrequency??state.receiver.frequency,e.deltaY<0?1:-1,place));
},{passive:false});
for(const element of [$('spectrum'),$('waterfall')]){
  element.addEventListener('wheel',e=>{if(ft8FixedScope()||!remote||!state?.owned||!e.deltaY)return;e.preventDefault();queueTune(RadioTuning.stepped(previewFrequency??state.receiver.frequency,e.deltaY<0?1:-1,step));},{passive:false});
}
for(const canvas of [$('spectrum'),$('waterfall')]){
  canvas.addEventListener('pointerdown',e=>{if(ft8FixedScope()||!remote||!state?.owned||e.button!==0)return;e.preventDefault();canvas.setPointerCapture(e.pointerId);drag={id:e.pointerId,canvas,x:e.clientX,base:previewFrequency??state.receiver.frequency,width:canvas.getBoundingClientRect().width,span:visibleSpan(),step};canvas.classList.add('dragging');});
  canvas.addEventListener('pointermove',e=>{if(!drag||drag.canvas!==canvas||drag.id!==e.pointerId||!state?.owned)return;const dx=e.clientX-drag.x;if(Math.abs(dx)<3)return;const frequency=RadioTuning.dragFrequency(drag.base,dx,drag.width,drag.span,drag.step);if(frequency!==(previewFrequency??state.receiver.frequency))queueTune(frequency);});
  const end=e=>{if(drag?.canvas===canvas&&drag.id===e.pointerId){drag=null;canvas.classList.remove('dragging');if(canvas.hasPointerCapture(e.pointerId))canvas.releasePointerCapture(e.pointerId);if(!tuneInFlight&&!desiredTune&&state?.receiver.frequency===previewFrequency){previewFrequency=null;updateState(state);}}};
  canvas.addEventListener('pointerup',end);canvas.addEventListener('pointercancel',end);canvas.addEventListener('lostpointercapture',end);
}
$('volume').oninput=()=>{if(audio)audio.gain.gain.value=Number($('volume').value);};
function connectAudio(session){
  if(audio!==session||!state?.owned)return;
  const query=new URLSearchParams({client:clientId,nr:$('audioSource').value==='rig'?'0':$('noiseReduction').value,algorithm:$('noiseMode').value,strength:$('wienerStrength').value,codec:'opus',source:$('audioSource').value});
  const socket=new WebSocket(`${location.protocol==='https:'?'wss':'ws'}://${location.host}${window.StationBase||''}/ws/audio?${query}`);
  window.RadioTraffic?.watch(socket);
  socket.binaryType='arraybuffer';session.socket=socket;
  socket.onmessage=({data})=>{
    if(audio!==session||session.socket!==socket)return;
    if(typeof data==='string'){const message=JSON.parse(data);if(message.notice)notify(message.notice);else session.player.push(message);}else session.player.push({opus:data});
  };
  socket.onclose=()=>{
    if(audio!==session||session.socket!==socket)return;
    session.player.push({reset:true});
    if(!leaseHeld||!state?.owned){stopAudio();return;}
    session.retryTimer=setTimeout(()=>connectAudio(session),1000);
  };
}
$('noiseReduction').onclick=()=>{
  $('noiseReduction').value=$('noiseReduction').value==='1'?'0':'1';
  updateNoiseButton();
  localStorage.setItem('radio.noise.enabled',$('noiseReduction').value);
  reconnectAudioForNoise();
};
$('noiseMode').onchange=()=>{
  localStorage.setItem('radio.noise.mode',$('noiseMode').value);updateNoiseButton();updateWienerControl();reconnectAudioForNoise();
};
$('wienerStrength').oninput=()=>{
  $('wienerStrengthValue').textContent=$('wienerStrength').value+'%';
  localStorage.setItem('radio.noise.wienerStrength',$('wienerStrength').value);
};
$('wienerStrength').onchange=()=>reconnectAudioForNoise();
function reconnectAudioForNoise(){
  if(audio){
    clearTimeout(audio.retryTimer);
    if(audio.socket){audio.socket.onclose=null;audio.socket.close();}
    audio.player.push({reset:true});connectAudio(audio);
  }
}
let dnrBusy=false;
function renderDnr(){
  const rigSource=$('audioSource').value==='rig',rig=state?.rig;
  $('noiseReduction').closest('label').hidden=rigSource;
  $('rigDnrControl').hidden=!rigSource;
  updateWienerControl();
  const known=typeof rig?.dnr_enabled==='boolean'&&Number.isInteger(rig?.dnr_level);
  const disabled=dnrBusy||!known||!state?.owned||!rig?.online||rig?.tx!==false||state?.demo;
  $('rigDnrToggle').disabled=disabled;$('rigDnrLevel').disabled=disabled;
  $('rigDnrToggle').textContent=known?`DNR · ${rig.dnr_enabled?'开':'关'}`:'DNR · —';
  $('rigDnrToggle').setAttribute('aria-pressed',String(known&&rig.dnr_enabled));
  $('rigDnrToggle').classList.toggle('is-active',Boolean(known&&rig.dnr_enabled));
  if(!editingRanges.has($('rigDnrLevel'))&&document.activeElement!==$('rigDnrLevel')){
    if(known)$('rigDnrLevel').value=String(rig.dnr_level);
    $('rigDnrValue').textContent=known?String(rig.dnr_level):'—';
  }
}
async function setDnr(enabled,level){
  if(dnrBusy)return;
  dnrBusy=true;renderDnr();
  try{updateState(await api('rig/dnr',{enabled,level}));}
  catch(error){notify(error.message);}
  finally{dnrBusy=false;$('rigDnrLevel').blur();renderDnr();}
}
$('rigDnrToggle').onclick=()=>setDnr(!state.rig.dnr_enabled,state.rig.dnr_level);
$('rigDnrLevel').oninput=()=>{$('rigDnrValue').textContent=$('rigDnrLevel').value;};
$('rigDnrLevel').onchange=()=>setDnr(state.rig.dnr_enabled,Number($('rigDnrLevel').value));
function renderAudioSources(){
  const rigAvailable=Boolean(state?.station_mode==='transceive'&&state?.rig.online);
  if(state&&!rigAvailable&&$('audioSource').value==='rig'){
    $('audioSource').value='sdr';localStorage.setItem('radio.audio.source','sdr');reconnectAudioForNoise();
  }
  renderDnr();
  for(const button of [$('audioSourceSdr'),$('audioSourceRig')]){
    const selected=button.dataset.audioSource===$('audioSource').value;
    button.setAttribute('aria-pressed',String(selected));button.classList.toggle('selected',selected);
    button.disabled=button.dataset.audioSource==='rig'&&!rigAvailable;
    button.title=button.dataset.audioSource==='rig'&&!rigAvailable?'电台来源当前不可用':'';
  }
}
for(const button of [$('audioSourceSdr'),$('audioSourceRig')])button.onclick=()=>{
  if(button.disabled||button.dataset.audioSource===$('audioSource').value)return;
  $('audioSource').value=button.dataset.audioSource;localStorage.setItem('radio.audio.source',$('audioSource').value);
  renderAudioSources();reconnectAudioForNoise();
};
renderAudioSources();
function renderListenControl(){const button=$('listen');button.textContent=audio?'暂停听音':audioStarting?'正在开启…':'开始收听';button.setAttribute('aria-pressed',String(Boolean(audio)));button.setAttribute('aria-busy',String(audioStarting));button.classList.toggle('primary',Boolean(audio));}
async function startAudio(){
  if(audio||audioStarting||!state?.owned)return;
  if($('audioSource').value==='rig'&&!state.rig.online){notify('电台离线，暂时无法收听电台声音');return;}
  const Context=window.AudioContext||window.webkitAudioContext;
  if(!Context){notify('当前浏览器不支持音频播放');return;}
  const generation=++audioGeneration;audioStarting=true;renderListenControl();
  let context,player,gain;
  try{
    context=new Context();await context.resume();player=await RadioAudio.createPlayer(context);player.onerror=error=>notify('音频解码失败：'+error.message);
    if(generation!==audioGeneration||!state?.owned){player.close();await context.close();return;}
    player.onpcm=(samples,rate)=>{if($('tuneMode').value==='RTTY'&&$('audioSource').value==='sdr')rttyDecoder.feed(samples,rate);};
    const node=player.node;gain=context.createGain();gain.gain.value=Number($('volume').value);
    const analyser=context.createAnalyser();analyser.fftSize=2048;analyser.smoothingTimeConstant=.7;
    node.connect(analyser);analyser.connect(gain);gain.connect(context.destination);
    window.dispatchEvent(new CustomEvent('demod-audio',{detail:{analyser}}));
    audio={context,node,gain,socket:null,player,retryTimer:null};renderListenControl();updateRttyControl();
    connectAudio(audio);
  }catch(error){if(player)player.close();if(gain)gain.disconnect();if(context&&context.state!=='closed')await context.close().catch(()=>{});if(generation===audioGeneration){if(audio?.context===context)audio=null;window.dispatchEvent(new CustomEvent('demod-audio',{detail:null}));notify('音频启动失败：'+error.message);}}
  finally{if(generation===audioGeneration){audioStarting=false;renderListenControl();}}
}
function stopAudio(){stopSstvSidetone();++audioGeneration;audioStarting=false;const previous=audio;audio=null;cwPanel?.monitor?.();if(previous){clearTimeout(previous.retryTimer);previous.socket?.close();previous.player.close();previous.gain.disconnect();previous.context.close().catch(()=>{});}renderListenControl();updateRttyControl();}
window.addEventListener('radio-state',()=>{if(!audio)window.dispatchEvent(new CustomEvent('demod-audio',{detail:null}));});
$('listen').onclick=()=>{if(audio||audioStarting){stopAudio();window.dispatchEvent(new CustomEvent('demod-audio',{detail:null}));}else startAudio();};
async function sendHeartbeat(){
  if(!remote||!leaseHeld||!state?.owned||heartbeatPending)return;
  heartbeatPending=true;
  try{await api('receiver/heartbeat');}
  catch(error){
    if(error.status===409||error.status===403){leaseHeld=false;stopAudio();notify(error.message);}
    else if(leaseHeld)setTimeout(sendHeartbeat,1000);
  }
  finally{heartbeatPending=false;}
}
setInterval(sendHeartbeat,5000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)sendHeartbeat();});
setInterval(()=>{if(state)updateOverlay();},1000);
window.addEventListener('pagehide',()=>{if(remote&&leaseHeld&&state?.owned){leaseHeld=false;fetch('/api/receiver/release',{method:'POST',headers:{'Content-Type':'application/json','X-Receiver-Client':clientId},body:'{}',keepalive:true}).catch(()=>{});}});
connect();
