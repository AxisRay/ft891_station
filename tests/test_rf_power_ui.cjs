const fs=require('fs'),vm=require('vm'),assert=require('assert');
const code=fs.readFileSync('static/app.js','utf8');
const nodes=new Map();
const get=id=>{if(!nodes.has(id))nodes.set(id,{value:'5',textContent:'',hidden:true,disabled:false,classList:{toggle(){}}});return nodes.get(id);};
const presets=[5,15,30,50,100].map(watts=>({dataset:{watts:String(watts)},classList:{toggle(){}},setAttribute(){}}));
const calls=[],timers=[];
const context={remote:true,state:{owned:true,demo:false,epoch:3,rig:{online:true,tx:false,mode:'USB',power_setting:15}},
  $:get,editingRanges:new Set(),document:{activeElement:null,querySelectorAll:()=>presets,addEventListener(){}},window:{addEventListener(){}},
  setTimeout:f=>{timers.push(f);return timers.length;},clearTimeout(){},notify(){},
  api:async(path,body)=>{calls.push(body);return body.watts===100&&!body.confirmation?{requires_confirmation:true,confirmation:'single-use'}:{watts:body.watts};}};
vm.createContext(context);
vm.runInContext(code.slice(code.indexOf('let rfPowerBusy='),code.indexOf('function bandOf(')),context);
(async()=>{
  await context.setRFPower(100);
  assert.equal(calls.length,1);assert.equal(calls[0].confirmation,null);
  assert.equal(context.state.rig.power_setting,15);assert.equal(presets.at(-1).textContent,'100W');
  await context.setRFPower(100);
  assert.equal(calls[1].confirmation,'single-use');assert.equal(context.state.rig.power_setting,100);
  await context.setRFPower(100);timers.at(-1)();
  await context.setRFPower(100);
  assert.equal(calls.at(-1).confirmation,null,'expired confirmation must not be reused');
  await context.setRFPower(30);assert.equal(context.state.rig.power_setting,30);
  await context.setRFPower(100);get('rfPower').value='50';get('rfPower').oninput();
  await context.setRFPower(100);assert.equal(calls.at(-1).confirmation,null,'moving slider must clear 100W confirmation');
  context.state.rig.mode='AM';context.renderRFPower();
  assert.equal(get('rfPower').max,'25');assert(presets.filter(x=>Number(x.dataset.watts)>25).every(x=>x.disabled));
  console.log('PASS: 100W requires two actions; expiry, slider changes and AM limits handled');
})().catch(error=>{console.error(error);process.exitCode=1;});
