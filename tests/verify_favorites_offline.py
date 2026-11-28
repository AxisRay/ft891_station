"""Exercise browser-local favorite CRUD with no backend or network."""
import html
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    body = re.search(r'<body>([\s\S]*)</body>', (ROOT/'static/index.html').read_text()).group(1)
    css = '\n'.join((ROOT/'static'/name).read_text() for name in ('style.css','controls.css','rig-audio-spectrum.css','telemetry.css'))
    scripts = "document.querySelector('.receiver').classList.add('remote');localStorage.removeItem('radio.favorites.v1');\n"
    scripts += (ROOT/'static/tuning.js').read_text() + '\n' + (ROOT/'static/favorites.js').read_text()
    scripts += r'''
const check=(ok,text)=>{if(!ok)throw new Error(text);};
const list=document.getElementById('favoriteList');
let selected=null;
window.addEventListener('favorite-tune',event=>selected=event.detail);
const state={owned:true,receiver:{frequency:7100000,mode:'LSB',width:2400}};
window.dispatchEvent(new CustomEvent('radio-state',{detail:state}));
document.getElementById('favoriteAdd').click();
check(list.children.length===1,'add');
const frequency=list.querySelector('.favorite-frequency').getBoundingClientRect();
const actions=list.querySelector('.favorite-actions').getBoundingClientRect();
check(frequency.right<=actions.left,'frequency and icon actions must not overlap');
check(list.querySelector('.favorite-note').getBoundingClientRect().top>=list.querySelector('.favorite-tune').getBoundingClientRect().bottom,'note below frequency');
check(list.querySelector('.favorite-info').textContent==='LSB · 2.4 kHz','compact mode and bandwidth');
const noteRect=list.querySelector('.favorite-note').getBoundingClientRect(),infoRect=list.querySelector('.favorite-info').getBoundingClientRect();
check(noteRect.right<=infoRect.left&&Math.abs((noteRect.top+noteRect.bottom-infoRect.top-infoRect.bottom)/2)<1,'note before mode on same line');
check(list.firstElementChild.getBoundingClientRect().height<=74,'compact favorite card');
const favoriteGap=document.querySelector('.favorites-panel').getBoundingClientRect().top-document.getElementById('tuneForm').getBoundingClientRect().bottom;
check(favoriteGap>=8&&favoriteGap<=12,'favorites follow tuning panel');
check(list.querySelector('.favorite-edit').getAttribute('aria-label')==='编辑备注','accessible edit icon');
document.getElementById('favoriteAdd').click();
check(list.children.length===1,'duplicate');
let edit=list.querySelector('.favorite-actions button');edit.click();
const input=list.querySelector('input');input.value='<b>晚间通联</b>';edit.click();
check(JSON.parse(localStorage.getItem('radio.favorites.v1'))[0].note==='<b>晚间通联</b>','persist note');
check(list.querySelector('.favorite-note').textContent==='<b>晚间通联</b>'&&!list.querySelector('b'),'safe text');
list.querySelector('.favorite-tune').click();
check(selected.frequency===7100000&&selected.mode==='LSB'&&selected.width===2400,'recall data');
window.dispatchEvent(new StorageEvent('storage',{key:'radio.favorites.v1'}));
check(list.querySelector('.favorite-note').textContent==='<b>晚间通联</b>','reload notes');
state.owned=false;window.dispatchEvent(new CustomEvent('radio-state',{detail:state}));
check(list.querySelector('.favorite-tune').disabled,'no control disables recall');
list.querySelector('.favorite-actions button:last-child').click();
check(list.children.length===0&&JSON.parse(localStorage.getItem('radio.favorites.v1')).length===0,'delete');
const output=document.createElement('pre');output.id='favoriteResult';output.textContent='PASS: add, deduplicate, edit, persist, reload, safe notes, recall, ownership, delete';document.body.append(output);
'''
    with tempfile.TemporaryDirectory(prefix='radio-favorites-') as folder:
        fixture=Path(folder)/'favorites.html'
        fixture.write_text('<!doctype html><html><head><meta charset="utf-8"><style>'+css+'</style></head><body>'+body+'<script>'+scripts+'</script></body></html>')
        result=subprocess.run(['chromium','--headless','--no-sandbox','--disable-gpu','--disable-dev-shm-usage',
            '--disable-background-networking','--disable-component-update','--no-first-run',
            '--host-resolver-rules=MAP * ~NOTFOUND','--user-data-dir='+str(Path(folder)/'profile'),
            '--window-size=1280,720','--dump-dom',fixture.as_uri()],capture_output=True,text=True,timeout=30,check=True)
        match=re.search(r'<pre id="favoriteResult">([\s\S]*?)</pre>',result.stdout)
        assert match,result.stderr[-1500:]
        print(html.unescape(match.group(1)))


if __name__=='__main__':
    main()
