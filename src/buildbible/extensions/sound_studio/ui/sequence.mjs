import { clamp, clips, current, endAt, localTime, nearest, playable, resize, weights } from './speech.mjs';

export const tag=(name, cls, text)=>{
  const e=document.createElement(name); if(cls)e.className=cls; if(text!=null)e.textContent=text; return e;
};
export function action(text,fn,label=text){
  const b=tag('button','k-btn is-small',text); b.type='button'; b.title=label; b.setAttribute('aria-label',label);
  b.onclick=fn; return b;
}
export function input(label,type='text',value=''){
  const e=tag('input','k-input');e.type=type;e.value=value;e.setAttribute('aria-label',label);return e;
}
export function download(blob,name){
  const a=tag('a'); a.href=URL.createObjectURL(blob); a.download=name; a.click(); setTimeout(()=>URL.revokeObjectURL(a.href),30000);
}
export function wav(buffer) {
  const count=buffer.numberOfChannels, size=buffer.length*count*2;
  const bytes=new ArrayBuffer(44+size), view=new DataView(bytes);
  const word=(i,s)=>[...s].forEach((c,j)=>view.setUint8(i+j,c.charCodeAt(0)));
  const u32=(i,v)=>view.setUint32(i,v,true),u16=(i,v)=>view.setUint16(i,v,true);
  word(0,'RIFF');u32(4,size+36);word(8,'WAVEfmt ');u32(16,16);u16(20,1);u16(22,count);
  u32(24,buffer.sampleRate);u32(28,buffer.sampleRate*count*2);u16(32,count*2);u16(34,16);word(36,'data');u32(40,size);
  for(let c=0;c<count;c++){
    const channel=buffer.getChannelData(c);
    for(let i=0;i<channel.length;i++)view.setInt16(44+(i*count+c)*2,Math.round(clamp(channel[i],-1,1)*32767),true);
  }
  return new Blob([bytes],{type:'audio/wav'});
}

export function paintWave(canvas,buffer,from=0,len=buffer.duration){
  const g=canvas.getContext('2d'), w=canvas.width, h=canvas.height, data=buffer.getChannelData(0);
  const offset=Math.round(from*buffer.sampleRate), step=len*buffer.sampleRate/w;
  g.clearRect(0,0,w,h);g.fillStyle='#78ece2';
  for(let i=0;i<w;i++){
    let hi=0,lo=0;
    for(let n=Math.floor(offset+i*step); n<Math.min(data.length,offset+(i+1)*step); n+=Math.max(1,Math.floor(step/100))){
      hi=Math.max(hi,data[n]);lo=Math.min(lo,data[n]);
    }
    g.fillRect(i,h/2-hi*h*.48,1,Math.max(1,(hi-lo)*h*.48));
  }
}
function schedule(ctx,items,buffer,at) {
  const sources=[], start=ctx.currentTime;
  for(const t of items){
    if(t.at+t.len<=at)continue;
    const source=ctx.createBufferSource(), gain=ctx.createGain();
    source.buffer=buffer(t); gain.gain.value=t.gain; source.connect(gain);gain.connect(ctx.destination);
    const skip=Math.max(0,at-t.at);
    source.start(start+Math.max(0,t.at-at),t.from+skip,t.len-skip);
    sources.push(source);
  }
  return sources;
}
export function sequencer({scene,line,selectLine,frame,changed,message,arkit,visemes,send}){
  let context=null, playing=false, sources=[], tick=0, cursor=0, origin=0, scale=1, span=4, drag=null, serial=0;
  const buffers=new WeakMap(), node=tag('section','k-panel vo-seq'), header=tag('div','vo-bar');
  const board=tag('div','vo-board'), sheet=tag('div','vo-sheet'), needle=tag('i','vo-needle');
  const time=tag('output','vo-time'), toggle=action('▶',()=>playing?pause():play(),'Воспроизведение или пауза');
  const move=s=>{cursor=clamp(s,0,span);time.textContent=cursor.toFixed(3)+' с';
    needle.style.left='calc(var(--lane) + (100% - var(--lane)) * '+cursor/span+')';frame(cursor);};
  function pause() {
    serial++;cancelAnimationFrame(tick);
    for(const source of sources) {source.onended=null;source.stop();source.disconnect();}
    sources=[]; playing=false; toggle.textContent='▶';
  }
  function seek(t){pause();move(t);}
  const audio=()=>context??=new AudioContext();
  async function decode(t,bytes) {
    if(buffers.has(t))return buffers.get(t);
    const raw=bytes||Uint8Array.from(atob(t.audio.split(',')[1]),c=>c.charCodeAt(0)).buffer;
    const b=await audio().decodeAudioData(raw);
    if(b.duration>600||b.duration<.02)throw Error('Для одного дубля нужна запись от 0,02 до 600 секунд.');
    buffers.set(t,b);return b;
  }
  async function play(only=null){
    pause();
    const items=only?[only]:playable(scene());
    if(!items.length){message('Нет включённых дорожек.');return;}
    try {
      if(only)move(only.at);
      const end=only?only.at+only.len:endAt(scene());
      if(cursor>=end-.001)move(0);
      const mine=serial,ctx=audio();await ctx.resume();if(serial!==mine)return;
      origin=ctx.currentTime-cursor;sources=schedule(ctx,items,t=>buffers.get(t),cursor);
      playing=true; toggle.textContent='Ⅱ';
      function next(){
        if(!playing)return;
        move(Math.min(end,ctx.currentTime-origin));
        if(cursor>=end){pause();return;}
        tick=requestAnimationFrame(next);
      }
      next();
    }catch(e){pause();message(e.message);}
  }
  async function mixdown(){
    const items=playable(scene()), duration=endAt(scene());
    if(!items.length)throw Error('Нет дорожек для экспорта.');
    if(duration>600)throw Error('Один WAV ограничен десятью минутами.');
    const ctx=new OfflineAudioContext(2,Math.ceil(duration*44100),44100);
    schedule(ctx,items,t=>buffers.get(t),0);
    download(wav(await ctx.startRendering()),'scene.wav');
  }
  const transfer=action('Перенести в анимацию',send);
  transfer.classList.add('is-yes');
  const zoom=f=>{scale=clamp(scale*f,1,12);paint();};
  header.append(tag('h3','','Секвенсор'),action('↤',()=>seek(0),'В начало'),toggle,time,action('−',()=>zoom(.5),'Мельче'),action('+',()=>zoom(2),'Крупнее'),transfer);
  node.append(header,board);board.append(sheet);
  function lane(name,t,role=''){
    const row=tag('div','vo-row '+role), title=tag('div','vo-label'), area=tag('div','vo-area');
    const words=tag('span','',name); words.title=name;title.append(words);
    if(t){
      const mute=action('M',()=>{t.mute=!t.mute;update();},'Заглушить '+name);
      const solo=action('S',()=>{t.solo=!t.solo;update();},'Соло '+name);
      mute.setAttribute('aria-pressed',String(t.mute));solo.setAttribute('aria-pressed',String(t.solo));
      const gain=input('Громкость '+name,'range');Object.assign(gain,{min:0,max:2,step:.01,value:t.gain});
      gain.oninput=()=>{pause();t.gain=+gain.value;gain.title=Math.round(t.gain*100)+'%';changed();};
      title.append(mute,solo,gain);
    }
    area.onpointerdown=e=>{ if(e.target===area||role==='vo-ruler')seek((e.clientX-area.getBoundingClientRect().left)/area.clientWidth*span); };
    row.append(title,area);sheet.append(row);return area;
  }
  function update(){pause();changed();paint();}
  function place(clip,t){
    clip.style.left=t.at/span*100+'%';clip.style.width=t.len/span*100+'%';
  }
  function block(area,t,content,owner,editable=true){
    const clip=tag('div','vo-clip');place(clip,t);
    clip.append(content);area.append(clip);
    if(!editable){clip.style.pointerEvents='none';return;}
    const left=tag('i','vo-trim left'),right=tag('i','vo-trim right');clip.append(left,right);
    clip.title='Перетащи клип или потяни за край. Двойной щелчок — вернуть весь файл.';
    clip.ondblclick=()=>{resize(t,t.at-t.from,0,t.duration);update();};
    clip.onpointerdown=e=>{
      if(e.button!==0)return;
      pause();clip.setPointerCapture(e.pointerId);
      drag={x:e.clientX,at:t.at,from:t.from,len:t.len,kind:e.target,id:e.pointerId};
    };
    clip.onpointermove=e=>{
      if(!drag||drag.id!==e.pointerId)return;
      const d=(e.clientX-drag.x)*span/area.clientWidth;
      const {at,from,len,kind}=drag;
      if(kind===left){const shift=clamp(d,Math.max(-at,-from),len-.02);resize(t,at+shift,from+shift,len-shift);}
      else if(kind===right)resize(t,at,from,len+d);
      else resize(t,at+d,from,len);
      place(clip,t);
    };
    clip.onpointerup=e=>{
      if(!drag)return;
      const clicked=Math.abs(e.clientX-drag.x)<3;
      if(clicked){resize(t,drag.at,drag.from,drag.len);place(clip,t);}
      drag=null;
      if(owner&&line()!==owner){changed();selectLine(owner);}
      if(clicked){
        const delta=e.clientX-area.getBoundingClientRect().left;
        seek(delta/area.clientWidth*span);
        if(owner===line()||!owner)return;
      }
      else {changed();move(t.at);}
      paint();
    };
    clip.onpointercancel=()=>{if(drag)resize(t,drag.at,drag.from,drag.len);drag=null;paint();};
  }
  function paint() {
    span=Math.max(4,endAt(scene())+1);
    sheet.style.width=scale*100+'%';
    sheet.replaceChildren();
    const ruler=lane('Время',null,'vo-ruler');
    const step=[.1,.2,.5,1,2,5,10,20,30,60,120,300].find(s=>span/s<Math.max(5,board.clientWidth*scale/68))||600;
    for(let s=0;s<span-step*.25;s+=step){
      const mark=tag('span','',Number(s.toFixed(2))+' с');mark.style.left=s/span*100+'%';ruler.append(mark);
    }
    const text=lane('Реплика'),active=current(line());
    if(active)block(text,active,tag('span','',active.text||active.title),null,false);
    function sound(t,owner,index) {
      const area=lane(owner?'Голос '+(index+1):t.title,t,owner?'vo-speech':'vo-bed');
      const wave=tag('canvas');wave.width=960;wave.height=48;
      if(buffers.has(t))paintWave(wave,buffers.get(t),t.from,t.len);
      block(area,t,wave,owner);
      if(!owner)area.previousSibling.append(action('×',()=>{scene().beds=scene().beds.filter(b=>b!==t);update();},'Убрать '+t.title));
    }
    scene().lines.forEach((l,i)=>{if(current(l))sound(current(l),l,i);});
    if(!clips(scene()).length)lane('Голос');
    const poses=lane('Виземы ≈'), curves=lane('Мимика',null,'vo-curves');
    if(active&&(active.voice||active.camera||Object.keys(active.keys).length)) {
      const trace=tag('canvas'), labels=tag('div','vo-poses');trace.width=960;trace.height=56;
      const g=trace.getContext('2d'), rows=[];
      for(let i=0;i<=240;i++)rows.push(weights(active,active.from+active.len*i/240,arkit));
      for(const [k,color] of [['jawOpen','#dfac54'],['mouthFunnel','#60d5d9'],['browInnerUp','#b597ff']]){
        g.beginPath();g.strokeStyle=color;g.lineWidth=2;
        rows.forEach((v,i)=>g.lineTo(i*4,53-v[k]*49));g.stroke();
      }
      const n=clamp(Math.round(active.len*6),1,60);
      let prior='';
      for(let i=0;i<n;i++){
        const v=nearest(rows[Math.round(240*(i+.5)/n)],visemes);
        if(v.id===prior)continue;
        prior=v.id;
        const mark=tag('span','',v.letters.split(' ')[0]);mark.style.left=i*100/n+'%';mark.title=v.says;labels.append(mark);
      }
      block(poses,active,labels,null,false);block(curves,active,trace,null,false);
    }
    for(const t of scene().beds)sound(t,null,0);
    sheet.append(needle);move(cursor);
  }
  return {node,transfer,paint,seek,play,pause,mixdown,decode,buffer:t=>buffers.get(t),get cursor(){return cursor;},
    dispose(){pause();context?.close();}};
}
