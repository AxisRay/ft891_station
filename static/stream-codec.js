(function(root){
  'use strict';
  function decodeSpectrum(buffer){
    if(!(buffer instanceof ArrayBuffer)||buffer.byteLength<40)throw new Error('频谱数据包不完整');
    const view=new DataView(buffer);
    if(view.getUint32(0,true)!==0x31305053)throw new Error('频谱数据格式不支持');
    const count=view.getUint32(8,true);
    if(buffer.byteLength!==40+count)throw new Error('频谱数据长度不一致');
    const bytes=new Uint8Array(buffer,40),bins=new Float32Array(count);
    for(let i=0;i<count;i++)bins[i]=bytes[i]/2-127.5;
    return {type:'spectrum',epoch:view.getUint32(4,true),center:view.getFloat64(12,true),sample_rate:view.getFloat64(20,true),time:view.getFloat64(28,true),independent:Boolean(view.getUint32(36,true)),bins};
  }
  const api={decodeSpectrum};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.RadioStream=api;
})(globalThis);
