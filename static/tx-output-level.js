/* Values are acknowledged by the server after writing PCM to the USB sound card. */
(()=>{
  const bar=document.getElementById('txOutputBar'),fill=document.getElementById('txOutputFill');
  const value=document.getElementById('txOutputValue'),status=document.getElementById('txOutputStatus');
  const mixerLabel=document.getElementById('txMixerStatus');
  let active=false,lastLevel=0;
  function reset(text){fill.style.width='0%';bar.setAttribute('aria-valuenow','-60');value.textContent='— dBFS';status.textContent=text;bar.classList.remove('clipping');}
  window.addEventListener('ptt-transmit',event=>{active=event.detail===true;lastLevel=0;reset(active?'等待树莓派输出回报':'等待发射');});
  window.addEventListener('tx-output-mixer',event=>{
    const mixer=event.detail;
    mixerLabel.textContent=mixer?(mixer.muted?'USB 声卡已静音':`USB 输出 ${mixer.percent}% · ${mixer.db} dB`):'';
  });
  window.addEventListener('tx-output-level',event=>{
    if(!active)return;
    const level=event.detail;
    if(!Number.isFinite(level.rms_dbfs)||!Number.isFinite(level.peak_dbfs))return;
    lastLevel=performance.now();
    const db=Math.max(-60,Math.min(0,level.rms_dbfs));
    fill.style.width=((db+60)/60*100).toFixed(1)+'%';bar.setAttribute('aria-valuenow',String(db));
    value.textContent=`${level.rms_dbfs.toFixed(1)} dBFS`;
    status.textContent=level.clipping?'接近削波':level.rms_dbfs<-45?'电平偏低':`峰值 ${level.peak_dbfs.toFixed(1)} dBFS`;
    bar.classList.toggle('clipping',level.clipping===true);
  });
  setInterval(()=>{if(active&&lastLevel&&performance.now()-lastLevel>1000){lastLevel=0;reset('输出电平回报中断');}},250);
})();
