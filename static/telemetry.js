(()=>{
  'use strict';
  if(!document.querySelector('.receiver.remote'))return;
  let state=null,analyser=null,lastDraw=0,frame=null;
  let swrSamples=[],lastSwrUpdate=null;
  function catToSwr(raw){
    const points=[[12,1.0],[39,1.35],[65,1.5],[89,2.0],[242,5.0]];
    if(raw<=12)return 1.0;
    for(let i=1;i<points.length;i++){
      const [x0,y0]=points[i-1],[x1,y1]=points[i];
      if(raw<=x1)return y0+(raw-x0)*(y1-y0)/(x1-x0);
    }
    return null;
  }
  function catToSmeter(raw){
    const points=[[0,-54],[10,-48],[65,-24],[95,-12],[130,0],[150,10],[170,20],[190,30],[210,40],[235,50],[255,60]];
    raw=Math.max(0,Math.min(255,raw));
    for(let i=1;i<points.length;i++){
      const [x0,y0]=points[i-1],[x1,y1]=points[i];
      if(raw<=x1){const db=y0+(raw-x0)*(y1-y0)/(x1-x0);return db<=0?'S'+(9+db/6).toFixed(1):'S9 +'+db.toFixed(1)+' dB';}
    }
  }
  const canvas=document.getElementById('demodAudioCanvas');
  window.addEventListener('radio-state',event=>{
    const next=event.detail;
    if(!next.rig.online||next.rig.tx!==true||next.station_mode!=='transceive'||state?.epoch!==next.epoch){
      swrSamples=[];lastSwrUpdate=null;
    }
    state=next;
    const reading=state.rig.meters?.swr;
    if(state.rig.online&&state.rig.tx===true&&state.station_mode==='transceive'&&reading&&
       Number.isFinite(reading.raw)&&reading.raw>=0&&reading.raw<=255&&
       Number.isFinite(reading.updated)&&reading.updated!==lastSwrUpdate&&
       Math.abs(Date.now()/1000-reading.updated)<3){
      swrSamples.push({raw:reading.raw,updated:reading.updated});lastSwrUpdate=reading.updated;
    }
  });
  window.addEventListener('radio-spectrum',event=>{frame=event.detail;});
  window.addEventListener('demod-audio',event=>{analyser=event.detail?.analyser||null;});
  function render(now){
    requestAnimationFrame(render);
    if(document.hidden||now-lastDraw<80)return;
    lastDraw=now;
    let peak=null;
    if(frame&&state?.sdr.online&&frame.epoch===state.epoch&&Date.now()/1000-frame.time<2){
      const bounds=state.receiver.passband||[state.receiver.frequency-state.receiver.width/2,state.receiver.frequency+state.receiver.width/2];
      const base=frame.center-frame.sample_rate/2,spacing=frame.sample_rate/frame.bins.length;
      const first=Math.max(0,Math.floor((bounds[0]-base)/spacing)),last=Math.min(frame.bins.length-1,Math.ceil((bounds[1]-base)/spacing));
      for(let i=first;i<=last;i++)if(Number.isFinite(frame.bins[i]))peak=peak===null?frame.bins[i]:Math.max(peak,frame.bins[i]);
    }
    document.getElementById('sdrStrengthValue').textContent=peak===null?'— dBFS':peak.toFixed(1)+' dBFS';
    const source=document.getElementById('audioSource').value;
    document.getElementById('audioSpectrumTitle').textContent=source==='rig'?'电台音频频谱':'SDR 解调音频';
    for(const [key,id,tx] of [['s','S',false],['swr','Swr',true],['power','Power',true]]){
      let reading=state?.rig.meters?.[key];
      if(key==='swr'){
        swrSamples=swrSamples.filter(sample=>Date.now()/1000-sample.updated<3);
        reading=swrSamples.reduce((peak,sample)=>!peak||sample.raw>peak.raw?sample:peak,null);
      }
      const valid=state?.rig.online&&state.rig.tx===tx&&reading&&Date.now()/1000-reading.updated<(key==='swr'?3:2);
      const label=document.getElementById('meter'+id+'Value');
      const swr=key==='swr'&&valid?catToSwr(reading.raw):null;
      label.textContent=valid?(key==='s'?catToSmeter(reading.raw):key==='swr'?(swr===null?'>5.0':swr.toFixed(2)):String(reading.raw)):'—';
      label.title=valid?(key==='swr'?'最近 3 秒峰值 · ':'')+'CAT 原始值 '+reading.raw:'';
      const meter=document.getElementById('meter'+id);
      meter.value=key==='swr'?(valid?(swr??5):1):(valid?reading.raw:0);
      if(key==='swr')meter.setAttribute('aria-valuetext',valid?'最近 3 秒 SWR 峰值 '+label.textContent:'暂无有效 SWR 回读');
    }
    const rect=canvas.getBoundingClientRect(),dpr=Math.min(devicePixelRatio||1,2);
    const w=Math.max(1,rect.width),h=Math.max(1,rect.height);
    if(canvas.width!==Math.round(w*dpr)||canvas.height!==Math.round(h*dpr)){canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);}
    const ctx=canvas.getContext('2d');ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,w,h);
    ctx.strokeStyle='#23303d';
    for(let i=1;i<4;i++){ctx.beginPath();ctx.moveTo(0,h*i/4);ctx.lineTo(w,h*i/4);ctx.stroke();}
    const active=analyser&&analyser.context.state==='running'&&state?.owned&&!state?.muted;
    document.getElementById('demodAudioStatus').textContent=active?'播放中':state?.muted?'静音':'';
    if(!active)return;
    const values=new Float32Array(analyser.frequencyBinCount);analyser.getFloatFrequencyData(values);
    const count=Math.min(values.length,Math.ceil(6000*analyser.fftSize/analyser.context.sampleRate));
    ctx.strokeStyle='#71e8d3';ctx.beginPath();
    for(let i=0;i<count;i++){const x=i/Math.max(1,count-1)*w,y=h*(1-Math.max(0,Math.min(1,(values[i]+100)/100)));if(i)ctx.lineTo(x,y);else ctx.moveTo(x,y);}
    ctx.stroke();
  }
  requestAnimationFrame(render);
})();
