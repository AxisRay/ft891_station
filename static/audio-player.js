/* HTTP-compatible PCM playback via standard AudioBufferSourceNode scheduling. */
(function(root){
  'use strict';
  class ScheduledPCMPlayer {
    constructor(context){
      this.context=context;this.node=context.createGain();this.rate=24000;
      this.nextTime=0;this.sources=new Set();this.closed=false;this.kind='scheduled';
    }
    reset(){
      for(const source of this.sources){try{source.stop();}catch(_){}source.disconnect();}
      this.sources.clear();this.nextTime=0;
    }
    push(message){
      if(this.closed)return;
      if(message.reset){this.reset();return;}
      if(message.rate&&Number.isFinite(message.rate)&&message.rate>=8000&&message.rate<=96000)this.rate=message.rate;
      if(!message.pcm)return;
      const view=new DataView(message.pcm),length=Math.floor(view.byteLength/2);
      if(!length)return;
      const now=this.context.currentTime;
      if(this.nextTime-now>.35)this.reset();
      if(this.nextTime<now+.005)this.nextTime=now+.16;
      const buffer=this.context.createBuffer(1,length,this.rate),channel=buffer.getChannelData(0);
      for(let i=0;i<length;i++)channel[i]=view.getInt16(i*2,true)/32768;
      const source=this.context.createBufferSource();source.buffer=buffer;source.connect(this.node);
      this.sources.add(source);
      source.onended=()=>{source.disconnect();this.sources.delete(source);};
      source.start(this.nextTime);this.nextTime+=length/this.rate;
    }
    close(){this.closed=true;this.reset();this.node.disconnect();}
  }
  async function createPCMPlayer(context){
    if(context.audioWorklet&&typeof root.AudioWorkletNode==='function'){
      try{
        await context.audioWorklet.addModule((root.StationBase||'')+'/static/audio-worklet.js?v=ring-efficient-4');
        const node=new root.AudioWorkletNode(context,'receiver-audio');
        return {node,kind:'worklet',push:message=>node.port.postMessage(message,message.pcm?[message.pcm]:[]),close:()=>{node.port.postMessage({reset:true});node.port.close();node.disconnect();}};
      }catch(_){/* Use the same HTTP-compatible path if the worklet cannot load. */}
    }
    return new ScheduledPCMPlayer(context);
  }
  async function createPlayer(context){
    if(!root['opus-decoder']?.OpusDecoder)throw new Error('Opus 解码器未加载，请刷新页面');
    const decoder=new root['opus-decoder'].OpusDecoder({sampleRate:24000,channels:1});
    await decoder.ready;
    let core;
    try{core=await createPCMPlayer(context);}catch(error){decoder.free();throw error;}
    let queue=Promise.resolve(),closed=false,generation=0,decodedSamples=0;
    const player={node:core.node,kind:'opus-'+core.kind,onerror:null,
      get decodedSamples(){return decodedSamples;},
      push(message){
        if(closed)return;
        if(message.reset){
          const version=++generation;
          core.push({reset:true});
          queue=queue.then(async()=>{if(closed||version!==generation)return;await decoder.reset();});
        }else if(message.opus){
          const version=generation;
          queue=queue.then(()=>{
            if(closed||version!==generation)return;
            const decoded=decoder.decodeFrame(new Uint8Array(message.opus));
            if(decoded.errors?.length)throw new Error(decoded.errors[0].message);
            if(!decoded.samplesDecoded)throw new Error('Opus 数据无法解码');
            const samples=decoded.channelData[0],pcm=new Int16Array(samples.length);
            for(let i=0;i<samples.length;i++)pcm[i]=Math.round(Math.max(-1,Math.min(1,samples[i]))*32767);
            player.onpcm?.(pcm,decoded.sampleRate);
            decodedSamples+=samples.length;
            core.push({rate:decoded.sampleRate,pcm:pcm.buffer});
          });
        }else core.push(message);
        queue=queue.catch(error=>{if(!closed){core.push({reset:true});player.onerror?.(error);}});
      },
      close(){if(closed)return;closed=true;generation++;core.close();queue.then(()=>decoder.free()).catch(()=>{});}
    };
    return player;
  }
  const api={ScheduledPCMPlayer,createPlayer};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.RadioAudio=api;
})(globalThis);
