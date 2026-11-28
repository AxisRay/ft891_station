/* Microphone PCM uplink. No local monitor and no recording storage. */
class RemoteTxAudio {
  constructor(client, onFailure){this.client=client;this.onFailure=onFailure;this.generation=0;this.micGeneration=0;}
  async openMicrophone(){
    if(!isSecureContext||!navigator.mediaDevices?.getUserMedia)throw new Error('麦克风需要通过 HTTPS 打开控制台');
    if(this.stream?.getAudioTracks().some(track=>track.readyState==='live'))return this.stream;
    if(this.micPending)return this.micPending;
    const generation=this.micGeneration;
    const pending=(async()=>{
      const stream=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true,noiseSuppression:true,autoGainControl:true},video:false});
      if(generation!==this.micGeneration){stream.getTracks().forEach(track=>track.stop());throw new Error('已取消发射');}
      this.stream=stream;
      stream.getAudioTracks().forEach(track=>track.onended=()=>this.fail('麦克风已断开'));
      return stream;
    })();
    this.micPending=pending;
    try{return await pending;}finally{if(this.micPending===pending)this.micPending=null;}
  }
  isReady(){return Boolean(this.node&&this.context?.state==='running'&&this.stream?.getAudioTracks().some(track=>track.readyState==='live'));}
  async warmMicrophone(){
    if(this.isReady())return;
    if(this.graphPending)return this.graphPending;
    const generation=this.micGeneration;
    const pending=(async()=>{
      const stream=await this.openMicrophone();
      if(generation!==this.micGeneration)throw new Error('已取消发射');
      const context=this.context=new AudioContext({sampleRate:48000,latencyHint:'interactive'});
      await context.resume();
      if(context.sampleRate!==48000)throw new Error('浏览器不支持 48 kHz 麦克风音频');
      await context.audioWorklet.addModule((window.StationBase||'')+'/static/tx-audio-worklet.js?v=low-latency-2');
      if(this.context!==context||generation!==this.micGeneration)throw new Error('已取消发射');
      const node=this.node=new AudioWorkletNode(context,'mic-uplink');
      const input=this.input=context.createMediaStreamSource(stream);
      const silence=this.silence=context.createGain();silence.gain.value=0;
      node.port.onmessage=event=>{
        // Idle microphone frames are discarded locally, never buffered/uploaded.
        if(node!==this.node||!this.uploading||this.uploadSource!=='microphone')return;
        const socket=this.socket;
        if(!socket||socket.readyState!==WebSocket.OPEN||socket.bufferedAmount>19200){this.fail('发射音频网络中断或积压，已停止发射');return;}
        socket.send(event.data);
      };
      context.onstatechange=()=>{if(context.state!=='running'&&this.uploading)this.fail('麦克风音频已暂停');};
      input.connect(node);node.connect(silence);silence.connect(context.destination);
    })();
    this.graphPending=pending;
    try{await pending;}catch(error){if(generation===this.micGeneration)this.stop();throw error;}
    finally{if(this.graphPending===pending)this.graphPending=null;}
  }
  async prepare(source='microphone'){
    this.stop({keepMicrophone:true});const generation=this.generation;
    this.uploadSource=source;
    try{
      if(!['rtty','ft8','sstv'].includes(source))await this.warmMicrophone();
      if(generation!==this.generation)throw new Error('已取消发射');
      const socket=this.socket=new WebSocket(`${location.protocol==='https:'?'wss':'ws'}://${location.host}${window.StationBase||''}/ws/tx-audio?client=${this.client}`);
      window.RadioTraffic?.watch(socket);
      await new Promise((resolve,reject)=>{
        const timer=setTimeout(()=>{socket.close();reject(new Error('发射音频连接超时'));},5000);
        this.cancelReady=()=>{clearTimeout(timer);reject(new Error('已取消发射'));};
        socket.onmessage=event=>{try{const message=JSON.parse(event.data);if(message.type==='ready'){clearTimeout(timer);this.cancelReady=null;window.dispatchEvent(new CustomEvent('tx-output-mixer',{detail:message.mixer}));resolve();}else if(message.type==='error'){clearTimeout(timer);reject(new Error(message.message));}}catch{}};
        socket.onerror=()=>{clearTimeout(timer);reject(new Error('发射音频连接失败'));};
        socket.onclose=()=>{clearTimeout(timer);reject(new Error('发射声卡未配置、不可用或发射未授权'));};
      });
      if(generation!==this.generation)throw new Error('已取消发射');
      socket.onmessage=event=>{try{const message=JSON.parse(event.data);if(message.type==='error')this.fail(message.message);else if(message.type==='mixer')window.dispatchEvent(new CustomEvent('tx-output-mixer',{detail:message.mixer}));else if(message.type==='tx_audio_level')window.dispatchEvent(new CustomEvent('tx-output-level',{detail:message}));}catch{}};
      socket.onclose=()=>this.fail('发射音频已断开');
      socket.onerror=()=>this.fail('发射音频连接异常');
      this.uploading=true;
    }catch(error){if(generation===this.generation)this.stop({keepMicrophone:true});throw error;}
  }
  async sendPcm(pcm,canContinue=()=>true){
    const bytes=new Uint8Array(pcm.buffer,pcm.byteOffset,pcm.byteLength),chunkSize=960;
    const started=performance.now();
    for(let offset=0;offset<bytes.length;offset+=chunkSize){
      if(!this.uploading||!canContinue())throw new Error('数字音频发射已取消或控制权已失效');
      const socket=this.socket;
      if(!socket||socket.readyState!==WebSocket.OPEN||socket.bufferedAmount>19200)throw new Error('发射音频链路中断或积压');
      const chunk=bytes.slice(offset,Math.min(bytes.length,offset+chunkSize));socket.send(chunk.buffer);
      const delay=this.uploadSource==='sstv'?Math.max(0,started+(offset+chunk.length)/96-performance.now()):10;
      await new Promise(resolve=>setTimeout(resolve,delay));
    }
  }
  fail(message){this.stop({keepMicrophone:true});this.onFailure(message);}
  stop({keepMicrophone=false}={}){
    this.generation++;
    this.uploading=false;
    this.uploadSource=null;
    this.cancelReady?.();this.cancelReady=null;
    if(this.socket){this.socket.onclose=null;this.socket.onerror=null;this.socket.close();this.socket=null;}
    if(!keepMicrophone){
      this.micGeneration++;this.micPending=null;
      this.graphPending=null;
      if(this.stream){this.stream.getTracks().forEach(track=>{track.onended=null;track.stop();});this.stream=null;}
      for(const key of ['input','node','silence']){this[key]?.disconnect();this[key]=null;}
      if(this.context){this.context.onstatechange=null;this.context.close().catch(()=>{});this.context=null;}
    }
  }
}
