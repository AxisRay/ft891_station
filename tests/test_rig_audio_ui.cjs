const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../static/rig-audio-spectrum.js'),'utf8');
function page(route){
  const listeners={},docListeners={},sockets=[],frames=[];
  const ctx={setTransform(){},clearRect(){},beginPath(){},moveTo(){},lineTo(){},stroke(){},fillText(){}};
  const elements={rigAudioPanel:{hidden:true},rigAudioStatus:{textContent:''},
    rigAudioCanvas:{width:0,height:0,getBoundingClientRect:()=>({width:320,height:100}),getContext:()=>ctx}};
  const document={hidden:false,getElementById:id=>elements[id],addEventListener:(name,fn)=>docListeners[name]=fn};
  class WebSocket{constructor(url){this.url=url;sockets.push(this);}close(){this.closed=true;this.onclose?.();}}
  const context={location:{pathname:route,protocol:'http:',host:'offline.local'},document,
    window:{addEventListener:(name,fn)=>listeners[name]=fn},devicePixelRatio:1,WebSocket,
    requestAnimationFrame:fn=>{frames.push(fn);return frames.length;},
    ResizeObserver:class{observe(){}},setTimeout:()=>1,clearTimeout(){},setInterval(){},Date,JSON,Number,Math};
  vm.runInNewContext(source,context);
  return {elements,listeners,docListeners,sockets,document,draw(){while(frames.length)frames.shift()();},
    state(online,muted=false){listeners['radio-state']?.({detail:{station_mode:'transceive',rig:{online},muted}});}};
}
const local=page('/panel');
local.state(true);assert.equal(local.sockets.length,0);assert.equal(local.elements.rigAudioPanel.hidden,true);
const remote=page('/remote');
remote.state(false);assert.equal(remote.sockets.length,0);
remote.state(true);assert.equal(remote.sockets.length,1);assert.equal(remote.elements.rigAudioPanel.hidden,false);
assert.match(remote.sockets[0].url,/\/ws\/rig-audio-spectrum\?view=remote$/);
remote.sockets[0].onmessage({data:JSON.stringify({type:'rig_audio_spectrum',bins:[-100,-20,-60],rms_dbfs:-12,peak_dbfs:-6})});
remote.draw();assert.match(remote.elements.rigAudioStatus.textContent,/RMS -12.0/);
remote.document.hidden=true;remote.docListeners.visibilitychange();assert.equal(remote.sockets[0].closed,true);
remote.document.hidden=false;remote.docListeners.visibilitychange();assert.equal(remote.sockets.length,2);
remote.state(true,true);assert.equal(remote.elements.rigAudioStatus.textContent,'发射期间暂停');
remote.state(false);assert.equal(remote.elements.rigAudioPanel.hidden,true);assert.equal(remote.sockets[1].closed,true);
console.log('PASS: remote-only audio FFT, radio power gating, status render, visibility cleanup');
