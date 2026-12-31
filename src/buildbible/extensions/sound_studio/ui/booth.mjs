import { question } from '/static/kit/work.mjs';
import { ARKIT, VISEMES } from '/api/workbench/ui/motion-studio/bench/facelang.mjs';
import { voiceScenePath } from '/api/workbench/ui/motion-studio/bench/voice-handoff.mjs';
import { mountPortrait } from './portrait.mjs';
import { mountRecorder } from './record.mjs';
import { action, input, paintWave, sequencer, tag } from './sequence.mjs';
import { bake, current, endAt, localTime, nearest, setKey, validScene, weights, channels, rotation } from './speech.mjs';
import { jobsFor, fileOf, freshScene, freshLine, makeTake } from './voice-jobs.mjs';

const group=(cls,...children)=>{const div=tag('div',cls);div.append(...children);return div;};
const menu=(label,items=[])=>{
  const e=tag('select','k-input');e.setAttribute('aria-label',label);
  for(const [k,v] of items)e.add(new Option(v,k));
  return e;
};
function range(label,value,change){
  const el=input(label,'range');Object.assign(el,{min:0,max:1,step:.01,value});
  const format=v=>label.endsWith('мс')?String(Math.round(v*200)):v.toFixed(2);
  const out=tag('output','',format(value));
  el.oninput=()=>{out.textContent=format(+el.value);change(+el.value);};
  return {el,row:group('vo-range',tag('span','',label),el,out),set(v){
    if(document.activeElement!==el||!el.matches(':active')){el.value=v;out.textContent=format(v);}
  }};
}
export function booth(project,original,requested='') {
  let scene=freshScene(project.id),line=scene.lines[0],dirty=false,busy=false,closed=false,voiceStatus={},character=null,matched=[];
  let scenePath='';
  const root=tag('section','vo-app'), msg=tag('div','vo-msg'), doc=input('Название сцены','text',scene.title);
  msg.setAttribute('role','status');
  const message=text=>{msg.textContent=text;};
  const jobs=jobsFor(project,message);
  const title=tag('span','vo-state','Черновик'), changed=()=>{dirty=true;title.textContent='Не сохранено';};
  const files=menu('Сохранённые сцены'), cancel=action('Отменить задание',()=>jobs.cancel().catch(e=>message(e.message)));
  const sceneSave=action('Сохранить',()=>run(save));sceneSave.classList.add('is-yes');
  cancel.hidden=true;
  const header=group('vo-bar vo-top',tag('h2','','Студия звука'),doc,title,files,
    action('Новая',()=>run(()=>openScene(null))),sceneSave,action('Свести WAV',()=>run(()=>seq.mixdown())),cancel);
  doc.oninput=()=>{scene.title=doc.value;changed();};
  files.onchange=()=>{const path=files.value;files.value='';if(path)run(()=>openScene(path));};
  const lines=menu('Реплика'),text=tag('textarea','k-input'),voice=menu('Голос DRAMA-3'),direction=input('Как произнести'),description=input('Описание нового голоса');
  text.rows=2;text.maxLength=4000;text.placeholder='Введи текст реплики';text.setAttribute('aria-label','Текст реплики');
  description.placeholder='Опиши тембр и манеру речи';description.maxLength=500;
  direction.placeholder='Интонация и темп';direction.maxLength=500;
  const consent=input('Есть право использовать этот голос','checkbox'), count=menu('Дублей',[['1','1 дубль'],['2','2 дубля'],['3','3 дубля']]);
  const agree=tag('label','vo-agree');agree.append(consent,' Есть право использовать голос');
  const synth=action('Озвучить',()=>run(generate)),sync=action('Липсинк',()=>run(()=>lipsync(current(line))),'Липсинк выбранного дубля через Audio2Face');
  synth.classList.add('is-yes');
  const status=tag('small','vo-engine','Проверяю DRAMA-3…'), capture=tag('div','vo-rec'),takes=tag('div','vo-takes');
  const add=action('+ Реплика',()=>{
    if(busy||rec.active)return;
    const next={...freshLine(),character:line.character,voice:line.voice,description:line.description};
    scene.lines.push(next);changed();selectLine(next);
  });
  const chooseFile=input('Добавить запись','file');chooseFile.accept='audio/*';chooseFile.hidden=true;
  const kind=menu('Назначение записи',[['voice','Дубль'],['fx','Шумы'],['bed','Фон']]);
  chooseFile.onchange=()=>{
    const file=chooseFile.files[0];chooseFile.value='';
    if(file)run(()=>addFile(file,kind.value));
  };
  const editor=group('k-panel vo-editor',group('vo-bar',tag('h3','','Реплики'),lines,add),text,group('vo-bar',voice,count),description,direction,
    group('vo-bar',agree,synth),status,capture,group('vo-bar',tag('h3','','Дубли'),kind,action('Из файла',()=>chooseFile.click()),chooseFile,sync),takes);
  const fromBB=action('Из обработки',()=>run(async()=>{
    const source=original();
    if(!source)throw Error('Сначала выбери звук во вкладке «Обработка файла».');
    const blob=source.file||await fetch(source.url).then(r=>{if(!r.ok)throw Error('Файл недоступен.');return r.blob();});
    await addFile(new File([blob],source.title,{type:blob.type}),kind.value);
  }));
  editor.insertBefore(group('vo-bar',fromBB,action('Убрать реплику',()=>run(async()=>{
    if(await question('Убрать реплику?','Все её дубли будут убраны из сцены.',[['yes','Убрать']])!=='yes')return;
    scene.lines.splice(scene.lines.indexOf(line),1);if(!scene.lines.length)scene.lines.push(freshLine());changed();selectLine(scene.lines[0]);
  }))),takes);
  const shapes=tag('div','vo-shapes'), info=tag('small','vo-coverage'), pose=tag('output','vo-pose','—');
  const poseList=menu('Поставить визему',VISEMES.map(v=>[v.id,v.letters+' · '+v.says]));
  const keys=menu('Канал шейпкея',ARKIT.map(k=>[k,k]));
  const sliders=new Map();
  const inspector=group('k-panel vo-inspector',group('vo-bar',tag('h3','','Мимика и виземы'),pose),info);
  const coart=range('Переход, мс',.4,v=>edit(t=>{t.coart=v*.2;}));
  const mouth=range('Рот с камеры',0,v=>edit(t=>{t.blend.mouth=v;}));
  const upper=range('Верх с камеры',1,v=>edit(t=>{t.blend.upper=v;}));
  const putPose=action('Ключ',()=>edit((t,s)=>{
    const v=VISEMES.find(v=>v.id===poseList.value);
    for(const c of ARKIT)if(/^(jaw|mouth|tongue)/.test(c))setKey(t,c,s,v.shapes[c]||0);
  }),'Поставить визему на курсор');
  const erase=action('Снять ключи',()=>edit((t,s)=>{for(const c of ARKIT)setKey(t,c,s,null);}), 'Снять ключи мимики на текущем кадре');
  const extra=group('vo-extra');
  inspector.append(group('vo-bar',poseList,putPose),coart.row,mouth.row,upper.row,
    group('vo-bar',tag('h3','','Шейпкеи'),erase),shapes,keys,extra,
    tag('small','','≈ Ближайшая поза губ. Ползунок ставит ключ на курсоре.'));
  for(const c of channels){
    const slider=range(c,0,v=>edit((t,s)=>setKey(t,c,s,v)));sliders.set(c,slider);shapes.append(slider.row);
  }
  let custom;
  keys.onchange=()=>{
    const c=keys.value;custom=range(c,0,v=>edit((t,s)=>setKey(t,c,s,v)));
    extra.replaceChildren(custom.row);frame(seq.cursor);
  };
  const portrait=mountPortrait({project,onCharacter(value){
    character=value;
    if(value&&(line.character?.key!==value.key||line.character.sha!==value.sha)){line.character=value;changed();}
    controls();frame(seq.cursor);
  },onCoverage(c){matched=c.matched;controls();}});
  const seq=sequencer({scene:()=>scene,line:()=>line,selectLine,frame,changed,message,arkit:ARKIT,visemes:VISEMES,send:()=>run(send)});
  const rec=mountRecorder(capture,{projectId:project.id,onFrame:(values,head)=>{seq.pause();portrait.paint(values,head);},onTake:async take=>{
    if(closed||take.projectId!==project.id)return;
    try{await addFile(take.audio,'voice',{camera:take.faceTrack, title:'Микрофон'+(take.faceTrack?' + камера':'')});
      message('Запись добавлена. «Липсинк» отправит звук в проект для расчёта губ.');}
    catch(e){message(e.message);}
  }});
  const catalog=portrait.load();
  const recordButton=capture.querySelector('button');
  recordButton.addEventListener('click',()=>seq.pause(),true);
  root.append(header,group('vo-body',editor,portrait.node,inspector),msg,seq.node);
  function frame(at){
    const t=current(line),on=t&&at>=t.at&&at<=t.at+t.len;
    const values=on?weights(t,localTime(t,at),ARKIT):{};
    if(!rec.active)portrait.paint(values,on?rotation(t,localTime(t,at)):[0,0,0]);
    for(const [c,slider] of sliders)slider.set(values[c]||0);
    custom?.set(values[keys.value]||0);
    if(on&&(t.voice||t.camera||Object.keys(t.keys).length)){
      const sample=delta=>nearest(weights(t,localTime(t,at+delta),ARKIT),VISEMES).letters;
      pose.textContent='≈ '+sample(-.1)+'  ›  '+nearest(values,VISEMES).letters+'  ›  '+sample(.1);
    }else pose.textContent='—';
  }
  function edit(fn){
    const t=current(line);if(!t||busy||rec.active)return;
    seq.pause();
    if(seq.cursor<t.at||seq.cursor>t.at+t.len)seq.seek(t.at);
    fn(t,localTime(t,seq.cursor));changed();transferState(t);seq.paint();
  }
  function transferState(t){
    seq.transfer.disabled=busy||!portrait.canTransfer()||!t||(!t.voice&&!t.camera&&!Object.keys(t.keys).length);
  }
  function controls(){
    const t=current(line);
    synth.disabled=busy||!voiceStatus.ready||!text.value.trim()||!consent.checked||!(voice.value||description.value.trim());
    sync.disabled=busy||!t;
    sceneSave.disabled=busy; files.disabled=busy;lines.disabled=busy;add.disabled=busy;
    transferState(t);
    for(const c of inspector.querySelectorAll('input,button,select'))c.disabled=!t||busy;
    mouth.el.disabled=upper.el.disabled=busy||!t?.camera||!t?.voice;
    for(const option of keys.options)option.text=option.value+(character&&!matched.includes(option.value)?' · нет на риге':'');
    info.textContent=character?'На риге '+matched.length+' из '+ARKIT.length+' каналов':'Выбери персонажа для переноса';
    for(const [c,slider] of sliders){
      const missing=!!character&&!matched.includes(c);
      slider.row.classList.toggle('vo-missing',missing);
      slider.row.title=missing?'Нет на выбранном риге. Ключ останется в дорожке.':c;
    }
    seq.transfer.title='Сохранить сцену с дублями и открыть выбранный дубль в «Анимации персонажа»';
    cancel.hidden=!busy;
    editor.inert=busy;portrait.node.inert=busy;seq.node.inert=busy;doc.disabled=busy;
  }
  function updateVoice(){
    description.hidden=!!voice.value;
    consent.checked=false;
    controls();
  }
  lines.onchange=()=>{if(rec.active){lines.value=line.id;return;}selectLine(scene.lines.find(l=>l.id===lines.value));};
  text.oninput=()=>{line.text=text.value;changed();controls();
    if(lines.selectedIndex>=0)lines.selectedOptions[0].text='№ '+(lines.selectedIndex+1)+' · '+(line.text||'Реплика').slice(0,22);
  };
  direction.oninput=()=>{line.direction=direction.value;changed();};
  voice.onchange=()=>{line.voice=voice.value;updateVoice();changed();};
  description.oninput=()=>{line.description=description.value;updateVoice();changed();};
  consent.onchange=controls;
  function selectLine(l){
    if(!l||rec.active)return;
    line=l;seq.pause();text.value=l.text;direction.value=l.direction;voice.value=l.voice;description.value=l.description||'';
    updateVoice();refresh();seq.seek(current(l)?.at||0);
    if(character?.key!==l.character?.key||character?.sha!==l.character?.sha)void portrait.choose(l.character||'');
  }
  function refresh(){
    lines.replaceChildren(...scene.lines.map((l,i)=>new Option('№ '+(i+1)+' · '+(l.text||'Реплика').slice(0,22),l.id)));
    lines.value=line.id;takes.replaceChildren();
    for(const [i,t] of line.takes.entries()){
      const wave=tag('canvas');wave.width=360;wave.height=48;
      paintWave(wave,seq.buffer(t));
      const pick=action('',()=>{if(busy||rec.active)return;line.selected=t.id;changed();refresh();seq.seek(t.at);},'Выбрать дубль '+(i+1));
      pick.classList.add('vo-choice');pick.setAttribute('aria-pressed',String(t.id===line.selected));
      pick.append(tag('span','',String(i+1)),wave,tag('span','',t.duration.toFixed(2)+' с'));
      pick.title=t.title+' · '+(t.text||'')+(t.voice?' · Липсинк':'')+(t.camera?' · Камера':'');
      const listen=action('▶',()=>{pick.click();seq.play(t);},'Слушать дубль '+(i+1));
      takes.append(group('vo-bar',pick,listen,action('×',()=>run(async()=>{
        if(await question('Убрать дубль?',t.title,[['yes','Убрать']])!=='yes')return;
        line.takes.splice(i,1);if(line.selected===t.id)line.selected=line.takes[0]?.id||'';changed();
      }),'Убрать дубль '+(i+1))));
    }
    const t=current(line);
    if(t&&t.text!==line.text)takes.append(tag('small','','Текст этого дубля · '+(t.text||'без текста')));
    if(!t)takes.append(tag('small','','Озвучь текст, запиши голос или выбери файл.'));
    if(t)takes.append(action('Весь дубль',()=>{t.from=0;t.len=t.duration;changed();refresh();seq.seek(t.at);},'Снять подрезку дубля'));
    coart.set((t?.coart??.08)/.2);mouth.set(t?.blend.mouth??0);upper.set(t?.blend.upper??1);
    controls();seq.paint();
  }
  async function run(fn){
    if(closed||busy)return;
    if(rec.active){message('Закончи запись перед этой операцией.');return;}
    busy=true;jobs.reset();seq.pause();controls();
    try{await fn();}catch(e){message(e.message);}
    finally{busy=false;if(!closed)refresh();}
  }
  async function addFile(file,role,attrs={}){
    const t=await makeTake(file,seq,{text:line.text,...attrs});
    if(closed)return;
    if(role==='voice'){
      t.at=current(line)?.at??Math.min(1800,endAt(scene));line.takes.push(t);line.selected=t.id;
    }else{
      t.title=(role==='fx'?'Шумы':'Фон')+' · '+file.name;scene.beds.push(t);
    }
    changed();refresh();seq.seek(t.at);message('Добавлено · '+t.title);
    return t;
  }
  async function lipsync(t){
    if(!t)return;
    await jobs.track(t);changed();refresh();seq.seek(t.at);
    message('Липсинк рассчитан · '+t.voice.n+' кадров');
  }
  async function generate(){
    if(!consent.checked)return;
    const params={text:text.value.trim(),direction:direction.value.trim(),voice:voice.value,
      voice_description:voice.value?'':description.value.trim(),takes:+count.value,seed:crypto.getRandomValues(new Uint32Array(1))[0],consent:true};
    const made=[];
    await jobs.synth(params,async(file,ref)=>made.push(await addFile(file,'voice',{ref,title:'DRAMA-3 · '+file.name,params})));
    for(const t of made.reverse())await lipsync(t);
  }
  async function send(){
    const t=current(line);
    if(!t||!portrait.canTransfer()||character?.sha!==line.character?.sha)throw Error('Проверь версию персонажа.');
    if(!t.ref){t.ref=await project.upload(await fileOf(t));changed();}
    if(dirty||!scenePath||scene.active!==line.id||scene.cursor!==seq.cursor)await save();
    await portrait.transfer({track:bake(t,ARKIT),take:{id:t.id,title:t.title,ref:t.ref,scene:scenePath},at:t.at,from:t.from,len:t.len,cursor:seq.cursor});
    message('Дубль отправлен в «Анимацию персонажа».');
  }
  async function list(){
    const {assets=[]}=await project.workbench();
    files.replaceChildren(new Option('Открыть сцену…',''));
    for(const a of assets)if(/\/voice-scene-.*\.json$/i.test(a.file))files.add(new Option(a.asset.slice(12),a.file));
  }
  async function openScene(path){
    if(dirty&&await question('Сменить сцену?','Изменения не сохранены.',[['ok','Продолжить']])!=='ok')return;
    let next=freshScene(project.id);
    if(path){
      const response=await fetch(project.url('companion',path));
      if(!response.ok)throw Error('Не удалось открыть сцену.');
      const raw=await response.arrayBuffer();
      const sha=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',raw)),b=>b.toString(16).padStart(2,'0')).join('');
      if(path.split('/')[3]!==sha)throw Error('Версия сцены изменилась.');
      next=JSON.parse(new TextDecoder().decode(raw));
      if(!validScene(next,project.id))throw Error('Сцена повреждена или принадлежит другому проекту.');
      for(const t of [...next.lines.flatMap(l=>l.takes),...next.beds]){
        const buffer=await seq.decode(t);
        if(Math.abs(buffer.duration-t.duration)>.02)throw Error('Длительность записи изменилась.');
        if(t.ref){
          const bytes=await (await fileOf(t)).arrayBuffer();
          const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
          if(!t.ref.endsWith('@'+hash))t.ref='';
        }
      }
    }
    await catalog;
    scene=next;scenePath=path||'';doc.value=next.title;selectLine(next.lines.find(l=>l.id===next.active)||next.lines[0]);
    if(Number.isFinite(next.cursor))seq.seek(next.cursor);
    dirty=false;
    title.textContent=path?'Сохранено':'Черновик';message('');
  }
  async function save(){
    if(!validScene(scene,project.id))throw Error('Проверь дорожки сцены.');
    scene.active=line.id;scene.cursor=seq.cursor;
    const {stem}=await import('/static/kit/kit.mjs');
    const name='voice-scene-'+stem(scene.title,'scene').slice(0,30)+'-'+Date.now().toString(36)+'.json';
    const ref=await project.upload(new File([JSON.stringify(scene)],name,{type:'application/json'}));
    const [asset,sha]=ref.split('@');
    scenePath='assets/'+asset+'/revs/'+sha+'/'+name;
    dirty=false;title.textContent='Сохранено';message('Сцена с дублями сохранена в проекте.');await list();
  }
  async function engines(){
    try{
      voiceStatus=await project.act('sound-fx','drama_status',{});
      voice.replaceChildren(new Option('DRAMA-3 · По описанию',''),...(voiceStatus.voices||[]).map(v=>new Option(v.title,v.id)));
      voice.value=line.voice;
      status.textContent=(voiceStatus.ready?'DRAMA-3 · Локально':voiceStatus.reason||'DRAMA-3 недоступна')+' · Built with Fish Audio';
      updateVoice();
    }catch(e){status.textContent=e.message;}
  }
  const unload=e=>{if(dirty||busy||rec.active){e.preventDefault();e.returnValue='';}};
  window.addEventListener('beforeunload',unload);
  const dispose=()=>{closed=true;window.removeEventListener('beforeunload',unload);rec.dispose();jobs.dispose();seq.dispose();portrait.dispose();};
  window.addEventListener('pagehide',dispose,{once:true});
  refresh();keys.onchange();void engines();list().catch(e=>message(e.message));
  if(requested.startsWith('companion:')&&voiceScenePath(requested.slice(10)))
    void run(()=>openScene(requested.slice(10)));
  return {node:root,hide(){seq.pause();void rec.stop().catch(e=>message(e.message));},show(){refresh();void engines();},file:f=>run(()=>addFile(f,kind.value)),dispose};
}
