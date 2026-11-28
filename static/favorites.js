(()=>{
  'use strict';
  if(!document.querySelector('.receiver.remote'))return;
  const key='radio.favorites.v1',list=document.getElementById('favoriteList'),status=document.getElementById('favoriteStatus'),add=document.getElementById('favoriteAdd');
  let state=null,items=[];
  function load(){
    try{
      const saved=JSON.parse(localStorage.getItem(key)||'[]');
      items=Array.isArray(saved)?saved.filter(x=>x&&typeof x.id==='string'&&Number.isInteger(x.frequency)&&RadioTuning.validFrequency(x.frequency)&&['USB','LSB','CW','AM','FM'].includes(x.mode)&&Number.isInteger(x.width)&&x.width>=50&&x.width<=20000&&typeof x.note==='string').slice(0,100).map(x=>({...x,note:x.note.slice(0,160)})):[];
    }catch{items=[];}
  }
  function save(){try{localStorage.setItem(key,JSON.stringify(items));return true;}catch{status.textContent='浏览器无法保存收藏，请检查存储权限';return false;}}
  function availability(){
    add.disabled=!state||!RadioTuning.validFrequency(state.receiver.frequency)||!['USB','LSB','CW','AM','FM'].includes(state.receiver.mode);
    list.querySelectorAll('.favorite-tune').forEach(button=>button.disabled=!state?.owned);
  }
  function element(tag,cls,text){const node=document.createElement(tag);node.className=cls;if(text!==undefined)node.textContent=text;return node;}
  function icon(button,kind,label){
    const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');
    svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('fill','none');svg.setAttribute('stroke','currentColor');svg.setAttribute('stroke-width','1.6');svg.setAttribute('stroke-linecap','round');svg.setAttribute('stroke-linejoin','round');svg.setAttribute('aria-hidden','true');
    const paths={edit:['M16 3l5 5L8 21H3v-5L16 3z','M14 5l5 5'],remove:['M3 6h18','M9 6V3h6v3','M5 6l1 15h12l1-15','M10 10v7','M14 10v7'],save:['M5 12l4 4L19 6']};
    for(const d of paths[kind]){const path=document.createElementNS(ns,'path');path.setAttribute('d',d);svg.append(path);}
    button.replaceChildren(svg);button.title=label;button.setAttribute('aria-label',label);
  }
  function render(){
    list.replaceChildren();
    status.textContent=items.length?'共 '+items.length+' 个收藏':'暂无收藏';
    for(const item of items){
      const row=element('div','favorite-entry');
      const tune=element('button','favorite-tune');tune.type='button';
      const frequency=element('span','favorite-frequency',(item.frequency/1e6).toFixed(6)+' MHz');
      tune.onclick=()=>{if(state?.owned)window.dispatchEvent(new CustomEvent('favorite-tune',{detail:{...item}}));};
      const info=element('small','favorite-info',item.mode+' · '+Number((item.width/1000).toFixed(2))+' kHz');
      tune.append(frequency);
      const note=element('span','favorite-note',item.note||'未添加备注');
      note.title=item.note||'未添加备注';
      const input=element('input','favorite-note-input');input.type='text';input.maxLength=160;input.value=item.note;input.hidden=true;input.setAttribute('aria-label','频率收藏备注');
      const actions=element('div','favorite-actions'),edit=element('button','favorite-edit'),remove=element('button','favorite-delete danger');edit.type=remove.type='button';
      icon(edit,'edit','编辑备注');icon(remove,'remove','删除收藏');
      const cancel=()=>{input.hidden=true;note.hidden=false;input.value=item.note;icon(edit,'edit','编辑备注');};
      edit.onclick=()=>{
        if(input.hidden){input.hidden=false;note.hidden=true;icon(edit,'save','保存备注');input.focus();}
        else{item.note=input.value.trim().slice(0,160);note.textContent=item.note||'未添加备注';note.title=note.textContent;cancel();if(save())status.textContent='备注已保存';}
      };
      input.onkeydown=event=>{if(event.key==='Enter'){event.preventDefault();edit.click();}else if(event.key==='Escape'){event.preventDefault();cancel();}};
      remove.onclick=()=>{items=items.filter(x=>x.id!==item.id);const persisted=save();render();if(!persisted)status.textContent='删除尚未保存，浏览器存储不可用';};
      const details=element('div','favorite-details');details.append(note,input,info);
      actions.append(edit,remove);row.append(tune,actions,details);list.append(row);
    }
    availability();
  }
  add.onclick=()=>{
    if(add.disabled)return;
    const t=state.receiver;
    if(items.some(x=>x.frequency===t.frequency&&x.mode===t.mode&&x.width===t.width)){status.textContent='当前频率、模式和带宽已收藏';return;}
    if(items.length>=100){status.textContent='最多保存 100 个收藏';return;}
    items.push({id:crypto.randomUUID?crypto.randomUUID():Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,'0')).join(''),frequency:t.frequency,mode:t.mode,width:t.width,note:''});
    const persisted=save();render();status.textContent=persisted?'已收藏，可编辑备注':'收藏尚未保存，浏览器存储不可用';
  };
  window.addEventListener('radio-state',event=>{state=event.detail;availability();});
  window.addEventListener('storage',event=>{if(event.key===key){load();render();}});
  load();render();
})();
