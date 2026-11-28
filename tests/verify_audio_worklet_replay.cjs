/* Offline replay of measured PCM arrival timings; no browser/network/hardware. */
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const fixture=process.argv[2];
if(!fixture)throw new Error('Usage: node tests/verify_audio_worklet_replay.cjs <trace-directory> [old-worklet.js]');
function load(file){
 let Processor;
 vm.runInNewContext(fs.readFileSync(file,'utf8'),{
  sampleRate:48000,AudioWorkletProcessor:class{constructor(){this.port={};}},
  registerProcessor(name,value){Processor=value;}
 });
 return new Processor();
}
function replay(file,trace){
 const processor=load(file),out=new Float32Array(128),step=128/48000;
 let index=0,everStarted=false,underruns=0,silentSamples=0;
 for(let t=0;t<trace.at(-1)[0];t+=step){
  while(index<trace.length&&trace[index][0]<=t){
   const pcm=new Int16Array(trace[index][1]);pcm.fill(16384);
   processor.port.onmessage({data:{rate:24000,pcm:pcm.buffer}});index++;
  }
  const started=processor.started;out.fill(0);processor.process([],[[out]]);
  if(started&&!processor.started)underruns++;
  if(everStarted)for(const value of out)if(value===0)silentSamples++;
  everStarted ||= processor.started;
 }
 return {underruns,silenceMs:Math.round(silentSamples/48)};
}
const current=path.join(__dirname,'../static/audio-worklet.js');
for(const name of fs.readdirSync(fixture).filter(name=>name.startsWith('trace-')&&name.endsWith('.json'))){
 const trace=JSON.parse(fs.readFileSync(path.join(fixture,name),'utf8'));
 assert(trace.length>20,'trace must include a real pipeline run');
 const result=replay(current,trace);
 const previous=process.argv[3]?replay(process.argv[3],trace):null;
 console.log(name,JSON.stringify({current:result,previous}));
 if(!name.includes('-150'))assert.equal(result.underruns,0,name);
}
if(process.argv[3]){
 const base=JSON.parse(fs.readFileSync(path.join(fixture,'trace-rnnoise-32-0.json'),'utf8'));
 for(const duration of [.18,.20,.22]){
  const frames=Math.floor(base.reduce((sum,event)=>sum+event[1],0)/480);
  const regular=Array.from({length:frames},(_,i)=>[.1+i*.02,480]);
  const jitter=regular.map(([t,count])=>[t>=1.4&&t<1.4+duration?1.4+duration:t,count]);
  const next=replay(current,jitter),old=replay(process.argv[3],jitter);
  console.log('controlled network pause',duration,JSON.stringify({current:next,previous:old}));
  assert.equal(next.underruns,old.underruns,'same latency must retain the original underrun behavior');
 }
}
const processor=load(current),storage=processor.samples;
for(let i=0;i<1200;i++){
 const pcm=new Int16Array(480);pcm.fill(8192);
 processor.port.onmessage({data:{rate:24000,pcm:pcm.buffer}});
 for(let j=0;j<7;j++)processor.process([],[[new Float32Array(128)]]);
 assert.equal(processor.samples,storage,'ring storage must be reused');
 assert(processor.tail-processor.head<=processor.samples.length);
}
processor.port.onmessage({data:{reset:true}});
assert.equal(processor.head,0);assert.equal(processor.tail,0);assert.equal(processor.started,false);
console.log('PASS ring wrap, storage reuse, reset and actual arrival-time playback');

const ramp=load(current),pcm=new Int16Array(6000);
for(let i=0;i<pcm.length;i++)pcm[i]=i;
ramp.port.onmessage({data:{rate:24000,pcm:pcm.buffer}});
const output=new Float32Array(128);ramp.process([],[[output]]);
for(let i=0;i<output.length;i++)assert(Math.abs(output[i]-i*.5/32768)<1e-7,'resampling must preserve PCM values');
console.log('PASS PCM scaling and interpolation');
