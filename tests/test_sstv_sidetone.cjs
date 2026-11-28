const {test}=require('node:test');
const assert=require('node:assert/strict');
const {Sidetone}=require('../static/sstv.js');
test('sidetone uses active listening gain, switches sessions and stops immediately',()=>{
 let active=null;const players=[];
 const monitor=new Sidetone(()=>active,context=>{const p={context,node:{connect:gain=>p.gain=gain},push:pcm=>p.pcm=pcm,close:()=>p.closed=true};players.push(p);return p;});
 const pcm=new ArrayBuffer(9600);monitor.feed(pcm);assert.equal(players.length,0);
 active={context:{state:'running'},gain:{volume:.4}};monitor.feed(pcm);assert.equal(players.length,1);assert.equal(players[0].gain,active.gain);assert.equal(players[0].pcm.pcm,pcm);assert.equal(players[0].pcm.rate,48000);
 active.gain.volume=.2;monitor.feed(pcm);assert.equal(players.length,1);assert.equal(players[0].gain.volume,.2);
 active=null;monitor.feed(pcm);assert.equal(players[0].closed,true);
 active={context:{state:'running'},gain:{volume:.6}};monitor.feed(pcm);assert.equal(players.length,2);monitor.stop();assert.equal(players[1].closed,true);
});
