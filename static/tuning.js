/* Pure frequency arithmetic shared by the UI and offline checks. */
(function(root){
  'use strict';
  let frequencyRanges=[[9000,31000000],[60000000,260000000]];
  function formatHz(value){
    if(value>=1000000)return `${Number((value/1000000).toFixed(3))} MHz`;
    if(value>=1000)return `${Number((value/1000).toFixed(3))} kHz`;
    return `${value} Hz`;
  }
  function setRanges(ranges){
    if(!Array.isArray(ranges)||!ranges.length)return;
    const cleaned=ranges.filter(pair=>Array.isArray(pair)&&pair.length===2&&Number.isSafeInteger(pair[0])&&Number.isSafeInteger(pair[1])&&pair[1]>pair[0]).map(pair=>[pair[0],pair[1]]);
    if(cleaned.length)frequencyRanges=cleaned;
  }
  function getRanges(){return frequencyRanges.map(pair=>[pair[0],pair[1]]);}
  const validFrequency=hz=>Number.isSafeInteger(hz)&&frequencyRanges.some(([low,high])=>hz>=low&&hz<=high);
  function parseMHz(value){
    let text=String(value).trim();
    const grouped=/^(\d+)\.(\d{3})\.(\d{3})$/.exec(text);
    if(grouped)text=grouped[1]+'.'+grouped[2]+grouped[3];
    const match=/^(\d+)(?:\.(\d{1,6}))?$/.exec(text);
    if(!match)throw new Error('请输入 MHz 频率，最多 6 位小数，例如 7.123456');
    const hz=Number(match[1])*1000000+Number((match[2]||'').padEnd(6,'0'));
    if(!validFrequency(hz))throw new Error('频率范围：'+frequencyRanges.map(([low,high])=>`${formatHz(low)}–${formatHz(high)}`).join(' 或 '));
    return hz;
  }
  function stepped(base,count,step){
    if(!Number.isInteger(step)||step<1||step>100000000)throw new Error('调频增量需为 1–100000000 Hz 的整数');
    return Math.round(base)+Math.trunc(count)*step;
  }
  function dragFrequency(base,dx,width,span,step){return stepped(base,-Math.trunc(dx/Math.max(width,1)*span/step),step);}
  function aligned(base,step){
    const nearest=Math.round(base/step)*step;
    if(validFrequency(nearest))return nearest;
    return [Math.floor(base/step)*step,Math.ceil(base/step)*step].find(validFrequency)??base;
  }
  // Receiver defaults, not signal recognition or a regulatory band plan.
  function defaultMode(hz){
    if(hz>=60000000)return 'FM';
    const amateur=[[1800000,2000000],[3500000,4000000],[5300000,5450000],[7000000,7300000],[10100000,10150000],[14000000,14350000],[18068000,18168000],[21000000,21450000],[24890000,24990000],[28000000,29700000],[50000000,54000000]];
    if(amateur.some(([low,high])=>hz>=low&&hz<=high))return hz<10000000&&!(hz>=5300000&&hz<=5450000)?'LSB':'USB';
    return 'AM';
  }
  function defaultStep(hz,mode){
    if((hz>=7000000&&hz<=7300000)||(hz>=14000000&&hz<=14350000))return 1000;
    if(mode==='CW')return 10;
    if(mode==='USB'||mode==='LSB')return 100;
    if(mode==='FM')return hz>=136000000?12500:5000;
    return hz<2000000?1000:5000;
  }
  const defaultWidth=mode=>({USB:2400,LSB:2400,CW:500,AM:6000,FM:12000})[mode];
  const api={parseMHz,validFrequency,setRanges,getRanges,stepped,dragFrequency,aligned,defaultMode,defaultStep,defaultWidth};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.RadioTuning=api;
})(globalThis);
