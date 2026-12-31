// Source tracks remain immutable. The portrait and Motion Studio both read the same evaluated frames.
export const clamp = (x, min=0, max=1) => Math.max(min, Math.min(max,x));
export const lips = /^(jaw|mouth|tongue|cheekPuff)/;
export const channels = ['jawOpen','mouthFunnel','mouthPucker','mouthSmileLeft','mouthSmileRight','browInnerUp','eyeBlinkLeft','eyeBlinkRight'];
const mix = (a,b,f) => a+(b-a)*f;
export const current = line => line?.takes.find(t=>t.id===line.selected);
export const clips = scene => [...scene.lines.map(current),...scene.beds].filter(Boolean);
export const endAt = scene => Math.max(0,...clips(scene).map(t=>t.at+t.len));
export const localTime = (t,s) => t.from + clamp(s-t.at,0,t.len);
export function playable(scene) {
  const all=clips(scene);
  return all.filter(t=>!t.mute && (!all.some(c=>c.solo) || t.solo));
}
export function resize(t,at,from,len) {
  t.at=clamp(at,0,1800);
  t.from=clamp(from,0,Math.max(0,t.duration-.02));
  t.len=clamp(len,Math.min(.02,t.duration),t.duration-t.from);
}
export function validTrack(data) {
  return !!data && Array.isArray(data.channels) && data.channels.length>0 && data.channels.length<=256 &&
    data.channels.every(n=>typeof n==='string') && Number.isInteger(data.n) && data.n>0 && data.n<=144000 &&
    (!data.head||(Array.isArray(data.head)&&data.head.length===data.n*3&&data.head.every(Number.isFinite))) &&
    Number.isFinite(data.fps) && data.fps>0 && data.fps<=240 && Array.isArray(data.data) && data.data.length===data.channels.length*data.n &&
    data.data.every(Number.isFinite);
}
function channel(track,i,s,head=false) {
  if (!track || i<0) return 0;
  const f=clamp(s*track.fps,0,track.n-1), a=Math.floor(f), width=head?3:track.channels.length, values=head?track.head:track.data;
  if (!values) return 0;
  return mix(values[a*width+i]||0,values[Math.min(a+1,track.n-1)*width+i]||0,f-a);
}
export function setKey(t,name,s,value) {
  const frame=Math.round(s*60);
  const keys=(t.keys[name]||[]).filter(k=>k.frame!==frame);
  if (value!==null) keys.push({frame,value:clamp(value)});
  if(keys.length) t.keys[name]=keys.sort((a,b)=>a.frame-b.frame);
  else delete t.keys[name];
}
function keyValue(keys,s,base,width) {
  if (!keys?.length) return base;
  const frame=s*60, span=Math.max(1,width*60);
  const i=keys.findIndex(k=>k.frame>=frame);
  const prev=i===0?null:i<0?keys.at(-1):keys[i-1], next=i<0?null:keys[i];
  const a=prev?frame-prev.frame:Infinity, b=next?next.frame-frame:Infinity;
  if (prev && next && a+b<=span*2) return mix(prev.value,next.value,a/(a+b));
  return Math.min(a,b)>=span ? base : mix(a<b?prev.value:next.value,base,Math.min(a,b)/span);
}
export function weights(t,s,all) {
  const {voice,camera,blend,coart,keys}=t, result={};
  for (const name of all) {
    const vi=voice?.channels.indexOf(name)??-1, ci=camera?.channels.indexOf(name)??-1;
    const mouth=lips.test(name);
    const f=ci<0?0:vi<0?1:mouth?blend.mouth:blend.upper;
    const sample=time=>mix(channel(voice,vi,time),channel(camera,ci,time),f);
    let value=sample(s);
    if(mouth && coart>0) value=.5*value+.25*(sample(s-coart/2)+sample(s+coart/2));
    result[name]=clamp(keyValue(keys[name],s,value,coart));
  }
  return result;
}
export const rotation=(t,s)=>[0,1,2].map(k=>channel(t.camera,k,s,true));
export function bake(t,all) {
  const fps=60, n=Math.max(1,Math.ceil(t.duration*fps)), data=[], head=[];
  if(!t.voice&&!t.camera&&!Object.keys(t.keys).length) throw Error('Сначала сделай липсинк, сними мимику или поставь ключи.');
  for(let i=0;i<n;i++) {
    const row=weights(t,i/fps,all);
    for(const c of all) data.push(Math.round(row[c]*10000)/10000);
    for(let k=0;k<3;k++)head.push(channel(t.camera,k,i/fps,true));
  }
  return {source:t.camera?'camera + voice':'voice',n,fps,channels:all,data,head,face_found:t.camera?.face_found??1,sound:t.audio};
}
// Approximate the nearest visible pose, never claim that this is a phoneme transcript.
export function nearest(values,visemes) {
  let best=visemes[0], score=Infinity;
  for (const v of visemes) {
    let d=0;
    for(const [k,val] of Object.entries(values)) if(lips.test(k)) d+=(val-(v.shapes[k]||0))**2;
    if(d<score){best=v;score=d;}
  }
  return best;
}
export function validScene(scene,project) {
  if(scene?.schema!=='bb.voice/1'||scene.project!==project||!Array.isArray(scene.lines)||!scene.lines.length||!Array.isArray(scene.beds)) return false;
  const ids=new Set();
  for(const l of scene.lines) if(!l||typeof l.id!=='string'||ids.has(l.id)||!Array.isArray(l.takes)||typeof l.text!=='string'||(l.takes.length&&!current(l)))return false;else ids.add(l.id);
  for(const t of [...scene.lines.flatMap(l=>l.takes),...scene.beds]){
    if(!t||typeof t.id!=='string'||ids.has(t.id)||!/^data:audio\/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/]+=*$/.test(t.audio))return false;
    ids.add(t.id);
    if(![t.at,t.from,t.len,t.duration,t.gain,t.coart,t.blend?.mouth,t.blend?.upper].every(Number.isFinite)||
        t.duration>600||t.at<0||t.at>1800||t.from<0||t.len<=0||t.from+t.len>t.duration+1e-6||t.gain<0||t.gain>2||!t.keys||
        (t.voice&&!validTrack(t.voice))||(t.camera&&!validTrack(t.camera)))return false;
    if(typeof t.keys!=='object'||Array.isArray(t.keys)||Object.keys(t.keys).some(k=>!/^[A-Za-z][A-Za-z0-9_]*$/.test(k)||k in Object.prototype))return false;
    if(Object.values(t.keys).some(ks=>!Array.isArray(ks)||ks.some((k,i)=>!k||!Number.isInteger(k.frame)||k.frame<0||!Number.isFinite(k.value)||(i>0&&ks[i-1].frame>=k.frame))))return false;
  }
  return true;
}
