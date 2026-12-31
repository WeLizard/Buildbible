import { validTrack } from './speech.mjs';

export const uid = () => globalThis.crypto?.randomUUID?.() || Date.now().toString(36)+'-'+Math.random().toString(36).slice(2);
export const freshLine = () => ({id:uid(),text:'',direction:'',voice:'',takes:[],selected:'',character:null});
export const freshScene = project => ({schema:'bb.voice/1',project,title:'Новая сцена',lines:[freshLine()],beds:[]});

export async function fileOf(t) {
  const b64=t.audio.split(',')[1], mime=t.audio.slice(5,t.audio.indexOf(';'));
  const ext=({ 'audio/mpeg':'mp3','audio/mp4':'m4a','audio/x-wav':'wav' })[mime]||mime.split('/')[1];
  return new File([Uint8Array.from(atob(b64),x=>x.charCodeAt(0))],'voice-'+t.id+'.'+ext,{type:mime});
}
export function audioURL(blob) {
  return new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onerror=()=>reject(Error('Не удалось прочитать запись.'));
    reader.onload=()=>resolve(reader.result.replace(/^data:.*?;base64,/, 'data:'+blob.type.split(';')[0]+';base64,'));
    reader.readAsDataURL(blob);
  });
}
export async function makeTake(file,seq,attrs) {
  const take={id:uid(),title:file.name,ref:'',gain:1,at:0,from:0,mute:false,solo:false,blend:{mouth:0,upper:1},coart:.08,keys:{},...attrs};
  if(file.size>64*1024*1024)throw Error('Для одного файла доступно до 64 МБ.');
  const bytes=await file.arrayBuffer(), buf=await seq.decode(take,bytes);
  take.duration=take.len=buf.duration;
  const mime=file.type.split(';')[0];
  if(!['audio/mpeg','audio/wav','audio/x-wav','audio/ogg','audio/webm','audio/mp4','audio/flac'].includes(mime)){
    const {wav}=await import('./sequence.mjs');
    take.audio=await audioURL(wav(buf));
  } else take.audio=await audioURL(file);
  return take;
}
export function jobsFor(project,notice) {
  let job=null, closed=false, cancelled=false;
  async function run(operation,inputs,params,label) {
    if(closed||cancelled)throw Error('Остановлено');
    notice(label);
    job=await project.start({operation,inputs,params,key:uid()});
    const id=job.id;
    try {
      if(cancelled)await project.cancel(id);
      let state=job;
      while(!['preview','failed','cancelled','error','done','uncertain','interrupted'].includes(state.status)){
        if(closed)throw Error('Окно закрыто');
        notice(label+' · '+(state.progress?.text|| (state.status==='queued'?'в очереди':'обработка')));
        await new Promise(resolve=>setTimeout(resolve,900));
        state=await project.job(id);
      }
      if(state.status!=='preview'||cancelled)throw Error(state.error||'Задание остановлено');
      return state;
    }finally{job=null;}
  }
  async function output(j,key) {
    const out=j.outputs?.[key];
    if(!out?.file||!out.sha)throw Error('В результате нет файла '+key);
    const response=await fetch(project.url('companion','jobs/'+j.id+'/'+out.file));
    if(!response.ok)throw Error('Не удалось открыть '+key+' ('+response.status+')');
    const bytes=await response.arrayBuffer();
    const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
    if(hash!==out.sha)throw Error('Версия файла изменилась.');
    return {bytes,ref:'job:'+j.id+'/'+key+'@'+out.sha};
  }
  async function synth(params,add) {
    const j=await run('sound-fx-drama',{},params,'DRAMA-3');
    for(let i=1;i<=params.takes;i++){
      const {bytes,ref}=await output(j,'take'+i);
      await add(new File([bytes],'Дубль '+i+'.wav',{type:'audio/wav'}),ref);
    }
  }
  async function track(t) {
    t.ref ||= await project.upload(await fileOf(t));
    const j=await run('face-voice',{sound:t.ref},{},'Липсинк');
    const {bytes,ref}=await output(j,'track');
    const raw=JSON.parse(new TextDecoder().decode(bytes));
    if(!validTrack(raw))throw Error('Сеть вернула неполную дорожку лица.');
    const {fps,n,data,channels,head}=raw;
    t.voice={fps,n,data,channels,head,ref};
  }
  return {synth,track,reset(){cancelled=false;},dispose(){closed=true;},
    async cancel(){cancelled=true;if(job)await project.cancel(job.id);}};
}
