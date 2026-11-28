/* Display metadata only. SSTV audio encoding and decoding run on the server. */
(function(root){
'use strict';
const MODES=Object.freeze({M2:{id:'M2',name:'Martin M2',width:320,height:256},R36:{id:'R36',name:'Robot 36',width:320,height:240}});
class Sidetone {
 constructor(getAudio,createPlayer=context=>new root.RadioAudio.ScheduledPCMPlayer(context)){this.getAudio=getAudio;this.createPlayer=createPlayer;this.session=null;this.player=null;}
 feed(pcm){
  const session=this.getAudio();
  if(!session||session.context.state==='closed'){this.stop();return;}
  if(this.session!==session){this.stop();this.session=session;this.player=this.createPlayer(session.context);this.player.node.connect(session.gain);}
  this.player.push({rate:48000,pcm});
 }
 stop(){this.player?.close();this.player=null;this.session=null;}
}
const api={MODES,Sidetone,modeInfo(id='M2'){if(!Object.hasOwn(MODES,id))throw new Error('不支持的 SSTV 模式');return MODES[id];}};
if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.RadioSSTV=api;
})(globalThis);
