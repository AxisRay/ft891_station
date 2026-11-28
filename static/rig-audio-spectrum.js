/* This display uses the radio's DATA OUT sound card, never Airspy demodulated audio. */
(()=>{
  'use strict';
  if(location.pathname!=='/remote')return;
  const panel=document.getElementById('rigAudioPanel'),canvas=document.getElementById('rigAudioCanvas'),status=document.getElementById('rigAudioStatus');
  let online=false,transmitting=false,socket=null,retry=null,bins=null,lastFrame=0,pending=null;
  function draw(){
    if(pending)return;
    pending=requestAnimationFrame(()=>{
      pending=null;if(panel.hidden)return;
      const rect=canvas.getBoundingClientRect(),dpr=Math.min(devicePixelRatio||1,2),w=Math.max(1,rect.width),h=Math.max(1,rect.height);
      if(canvas.width!==Math.round(w*dpr)||canvas.height!==h*dpr){canvas.width=Math.round(w*dpr);canvas.height=h*dpr;}
      const ctx=canvas.getContext('2d');ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,w,h);
      ctx.font='9px monospace';ctx.lineWidth=1;
      for(let i=0;i<=4;i++){
        const y=6+i*(h-14)/4;ctx.strokeStyle='#23303d';ctx.beginPath();ctx.moveTo(0,y);ctx.lineTo(w,y);ctx.stroke();
        ctx.fillStyle='#8296a8';ctx.fillText(`${-i*30} dBFS`,5,Math.max(9,y-2));
      }
      for(let i=1;i<6;i++){ctx.strokeStyle='#1c2a38';ctx.beginPath();ctx.moveTo(w*i/6,0);ctx.lineTo(w*i/6,h);ctx.stroke();}
      if(!bins)return;
      ctx.strokeStyle='#71e8d3';ctx.lineWidth=1.2;ctx.beginPath();
      bins.forEach((value,i)=>{const x=i/(bins.length-1)*w,y=6+Math.max(0,Math.min(1,-value/120))*(h-14);if(i)ctx.lineTo(x,y);else ctx.moveTo(x,y);});ctx.stroke();
    });
  }
  function close(){
    clearTimeout(retry);retry=null;
    const old=socket;socket=null;if(old)old.close();
    bins=null;lastFrame=0;draw();
  }
  function connect(){
    if(socket||!online||document.hidden)return;
    clearTimeout(retry);
    const ws=new WebSocket(`${location.protocol==='https:'?'wss':'ws'}://${location.host}/ws/rig-audio-spectrum?view=remote`);
    window.RadioTraffic?.watch(ws);
    socket=ws;status.textContent='连接电台声卡…';
    ws.onmessage=({data})=>{
      if(socket!==ws||!online)return;
      let message;try{message=JSON.parse(data);}catch{return;}
      if(message.type==='rig_audio_spectrum'&&!transmitting){
        if(!Array.isArray(message.bins)||message.bins.length<2||message.bins.length>8192||!message.bins.every(Number.isFinite))return;
        const previous=bins;
        bins=message.bins.map((value,i)=>previous&&previous.length===message.bins.length ? .65*previous[i]+.35*value : value);
        lastFrame=Date.now();status.textContent=`RMS ${message.rms_dbfs.toFixed(1)} · 峰值 ${message.peak_dbfs.toFixed(1)} dBFS`;draw();
      }else if(message.type==='rig_audio_status'&&!message.online){
        bins=null;status.textContent=transmitting?'发射期间暂停':'等待电台音频';status.title=message.error||'';draw();
      }
    };
    ws.onclose=()=>{if(socket!==ws)return;socket=null;bins=null;draw();status.textContent='音频频谱重连中';if(online&&!document.hidden)retry=setTimeout(connect,2000);};
    ws.onerror=()=>ws.close();
  }
  window.addEventListener('radio-state',({detail})=>{
    online=Boolean(detail.station_mode==='transceive'&&detail.rig.online);transmitting=Boolean(detail.muted);
    panel.hidden=!online;
    if(!online){close();return;}
    if(transmitting){bins=null;status.textContent='发射期间暂停';draw();}
    connect();draw();
  });
  document.addEventListener('visibilitychange',()=>{if(document.hidden)close();else connect();});
  window.addEventListener('pagehide',close);
  new ResizeObserver(draw).observe(canvas);
  setInterval(()=>{if(online&&lastFrame&&Date.now()-lastFrame>3000){bins=null;lastFrame=0;status.textContent='等待电台音频';draw();}},1000);
})();
