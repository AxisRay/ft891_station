/* RTTY modem adapted from OnAir's ITA2 modem (GPL-3.0-or-later).
 * Based on OnAir by Kristijonas Adomaitis; see LICENSE and README credits.
 */
(function(root){
  'use strict';
  const LETTERS=['','E','\n','A',' ','S','I','U','\r','D','R','J','N','F','C','K','T','Z','L','W','H','Y','P','Q','O','B','G','','M','X','V',''];
  const FIGURES=['','3','\n','-',' ','\'','8','7','\r','$','4','',',','!',':','(','5','"',')','2','#','6','0','1','9','?','&','','.','/',';',''];
  const FIGS=27,LTRS=31;
  function goertzel(samples,frequency,rate){const coeff=2*Math.cos(2*Math.PI*frequency/rate);let s1=0,s2=0;for(let i=0;i<samples.length;i++){const s0=samples[i]/32768+coeff*s1-s2;s2=s1;s1=s0;}return Math.max(0,s1*s1+s2*s2-coeff*s1*s2);}
  class Decoder{
    constructor({baud=45.45,mark=1500,shift=170,reverse=false,ontext=()=>{}}={}){this.configure({baud,mark,shift,reverse});this.ontext=ontext;this.pending=new Int16Array(0);this.figures=false;this.text='';this.clock=0;this.prev=true;this.frame=null;this.codes=[];}
    configure({baud=this.baud,mark=this.mark,shift=this.shift,reverse=this.reverse}){this.baud=Number(baud);this.mark=Number(mark);this.shift=Number(shift);this.reverse=Boolean(reverse);this.bitSamples=24000/this.baud;this.reset();}
    reset(){this.pending=new Int16Array(0);this.frame=null;this.clock=0;this.prev=true;this.figures=false;}
    feed(input,rate=24000){if(rate!==24000)return;const data=new Int16Array(this.pending.length+input.length);data.set(this.pending);data.set(input,this.pending.length);let pos=0;while(pos+240<=data.length){const x=data.subarray(pos,pos+240);pos+=120;let m=goertzel(x,this.reverse?this.mark+this.shift:this.mark,rate),s=goertzel(x,this.reverse?this.mark:this.mark+this.shift,rate);const bit=m>=s;if(!this.frame){if(this.prev&&!bit){this.frame={age:60,bit:0,code:0};}}else{this.frame.age+=120;if(this.frame.age>=this.bitSamples*(this.frame.bit===0?1.5:1)){this.frame.age-=this.bitSamples*(this.frame.bit===0?1.5:1);if(this.frame.bit<5){if(bit)this.frame.code|=1<<this.frame.bit;this.frame.bit++;}else if(this.frame.bit===5){if(bit)this.emit(this.frame.code);this.frame=null;}}}this.prev=bit;}this.pending=data.slice(pos);}
    emit(code){if(code===FIGS){this.figures=true;return;}if(code===LTRS){this.figures=false;return;}const ch=(this.figures?FIGURES:LETTERS)[code]||'';if(code===4)this.figures=false;if(ch&&ch!=='\r'){this.text=(this.text+ch).slice(-12000);this.ontext(this.text);}}
  }
  const TO_LETTERS=new Map(),TO_FIGURES=new Map();LETTERS.forEach((c,i)=>{if(c)TO_LETTERS.set(c,i);});FIGURES.forEach((c,i)=>{if(c)TO_FIGURES.set(c,i);});
  function encode(text,{baud=45.45,shift=170,mark=2125,reverse=false,rate=48000}={}){
    const segments=[[true,20]],bitTime=rate/baud;let figures=false;
    const put=(bit,duration=1)=>segments.push([bit,duration]);
    const putChar=code=>{put(false);for(let b=0;b<5;b++)put(Boolean(code&(1<<b)));put(true,1.5);};
    putChar(LTRS);
    for(const raw of String(text).toUpperCase()){
      if(raw==='\n'){putChar(8);putChar(2);continue;}
      let code=TO_LETTERS.get(raw),next=false;if(code===undefined){code=TO_FIGURES.get(raw);next=true;}if(code===undefined)continue;
      if(code!==4&&next!==figures){putChar(next?FIGS:LTRS);figures=next;}
      putChar(code);
    }
    put(true,2);
    const total=segments.reduce((sum,segment)=>sum+segment[1],0),out=new Int16Array(Math.ceil(total*bitTime));let phase=0,offset=0,elapsed=0;
    for(const [bit,duration] of segments){elapsed+=duration;const end=Math.min(out.length,Math.round(elapsed*bitTime)),isMark=reverse?!bit:bit,hz=isMark?mark:mark+shift;for(let j=offset;j<end;j++){out[j]=Math.round(Math.sin(phase)*12000);phase+=2*Math.PI*hz/rate;if(phase>2*Math.PI)phase-=2*Math.PI;}offset=end;}
    return out.slice(0,offset);
  }
  const supports=text=>Array.from(String(text).toUpperCase()).every(ch=>TO_LETTERS.has(ch)||TO_FIGURES.has(ch));
  const api={Decoder,encode,supports};if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.RadioRTTY=api;
})(globalThis);
