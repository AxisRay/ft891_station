const fs=require('fs'),vm=require('vm'),assert=require('assert');
const source=fs.readFileSync('static/app.js','utf8');
const nodes={audioSource:{value:'sdr'},audioSourceSdr:{dataset:{audioSource:'sdr'}},audioSourceRig:{dataset:{audioSource:'rig'}}};
for(const id of ['audioSourceSdr','audioSourceRig']){nodes[id].attributes={};nodes[id].classList={toggle(){}};nodes[id].setAttribute=(k,v)=>nodes[id].attributes[k]=v;}
let reconnects=0;
const context={state:null,$:id=>nodes[id],localStorage:{setItem(){}},reconnectAudioForNoise:()=>reconnects++,renderDnr(){}};
vm.createContext(context);vm.runInContext(source.slice(source.indexOf('function renderAudioSources'),source.indexOf('async function startAudio')),context);
assert(nodes.audioSourceRig.disabled,'unknown radio status disables radio source');
context.state={station_mode:'transceive',rig:{online:true}};context.renderAudioSources();
assert(!nodes.audioSourceRig.disabled);
nodes.audioSourceRig.onclick();assert.equal(nodes.audioSource.value,'rig');assert.equal(nodes.audioSourceRig.attributes['aria-pressed'],'true');assert.equal(reconnects,1);
context.state.rig.online=false;context.renderAudioSources();
assert(nodes.audioSourceRig.disabled);assert.equal(nodes.audioSource.value,'sdr');assert.equal(reconnects,2);
nodes.audioSourceRig.onclick();assert.equal(nodes.audioSource.value,'sdr');assert.equal(reconnects,2);
context.state.rig.online=true;context.renderAudioSources();nodes.audioSourceRig.onclick();nodes.audioSourceSdr.onclick();
assert.equal(nodes.audioSource.value,'sdr');assert.equal(nodes.audioSourceSdr.attributes['aria-pressed'],'true');
console.log('PASS: two audio buttons, online availability, offline fallback, selected states and reconnect');
