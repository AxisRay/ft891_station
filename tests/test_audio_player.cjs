const assert=require('node:assert/strict');
const decoderContext={console,TextDecoder,TextEncoder,WebAssembly,Uint8Array,performance,setTimeout,clearTimeout,Worker:class{}};
require('node:vm').runInNewContext(require('node:fs').readFileSync(require('node:path').join(__dirname,'../static/vendor/opus-decoder-0.7.11.min.js'),'utf8'),decoderContext);
globalThis['opus-decoder']=decoderContext['opus-decoder'];
const {ScheduledPCMPlayer,createPlayer}=require('../static/audio-player.js');
class Context{
  constructor(){this.currentTime=1;this.created=[];}
  createGain(){return {connect(){},disconnect(){}};}
  createBuffer(channels,length,rate){const data=new Float32Array(length);return {duration:length/rate,getChannelData:()=>data};}
  createBufferSource(){const source={connect(){},disconnect(){},start(at){this.startTime=at;},stop(){this.stopped=true;}};this.created.push(source);return source;}
}
const pcm=values=>{const buffer=new ArrayBuffer(values.length*2),view=new DataView(buffer);values.forEach((v,i)=>view.setInt16(i*2,v,true));return buffer;};
const context=new Context(),player=new ScheduledPCMPlayer(context);
player.push({pcm:pcm([0,16384,-32768])});
assert.deepEqual(Array.from(context.created[0].buffer.getChannelData(0)),[0,.5,-1]);
assert.equal(context.created[0].startTime,1.16);
player.push({pcm:pcm([100,200])});
assert.equal(context.created[1].startTime,1.16+3/24000);
player.push({reset:true});assert.equal(player.sources.size,0);assert(context.created.every(s=>s.stopped));
player.push({pcm:pcm(new Array(2400).fill(1))});context.currentTime=3;
player.push({pcm:pcm([1])});assert.equal(context.created.at(-1).startTime,3.16);
player.nextTime=100;player.push({pcm:pcm([2])});assert.equal(context.created.at(-1).startTime,3.16);
player.close();assert.equal(player.sources.size,0);
const count=context.created.length;player.push({pcm:pcm([3])});assert.equal(context.created.length,count);
(async()=>{
  const fallback=await createPlayer(new Context());assert.equal(fallback.kind,'opus-scheduled');fallback.onerror=error=>{throw error;};
  const silence=()=>new Uint8Array([0xf8,0xff,0xfe]).buffer;
  fallback.push({opus:silence()});for(let i=0;i<50&&fallback.decodedSamples<480;i++)await new Promise(resolve=>setTimeout(resolve,20));
  assert.equal(fallback.decodedSamples,480);
  fallback.push({reset:true});fallback.push({opus:silence()});for(let i=0;i<50&&fallback.decodedSamples<960;i++)await new Promise(resolve=>setTimeout(resolve,20));
  assert.equal(fallback.decodedSamples,960);
  fallback.close();fallback.close();
  console.log('PCM scheduling and HTTP-compatible Opus WASM decode/reset/cleanup checks passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
