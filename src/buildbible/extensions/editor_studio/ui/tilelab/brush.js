(function(){
'use strict';
const $=id=>document.getElementById(id);
const C=window.TLCore,IO=window.TLBrushIO;
const state={data:null,width:0,height:0,preview:null,painting:false,last:null,cursor:null,undo:[],redo:[],pending:false,waitingFor:null,finishResolve:null};
let paused = false, source = null, loadReply = null, workerFailure = null, workerStopped = false, lastCaptured = null;
const idleWaiters = new Set(), encoded = new WeakMap();
const description={
 heal:'Мягко усредняет рельеф в круге и продолжает правку через края тайла.',
 smooth:'Сглаживает меньшую область, чтобы убрать мелкий резкий перепад.',
 restore:'Возвращает исходную высоту под кистью, также с переходом через край.'
};
function status(text,error=false){const node=$('status');node.textContent=text;node.classList.toggle('tb-error',error)}
let worker;
try{worker=new Worker('./brush-worker.js')}catch(error){
 const message = 'Браузер заблокировал локальный Worker: '+error.message;
 status(message,true);
 window.BBModeExchange = {
   async capture(targetId, mode, previous) { return previous; },
   async receive(packet) { if (packet?.maps?.height) throw new Error(message); },
   pause() {}
 };
 return;
}
function options(){return{mode:$('brushMode').value,radius:Math.max(2,Math.min(state.width,state.height)*Number($('radius').value)/200),strength:Number($('strength').value)/100,softness:Number($('softness').value)/100}}
function updateLabels(){
 $('radiusValue').textContent=$('radius').value+'%';
 $('strengthValue').textContent=$('strength').value+'%';
 $('softnessValue').textContent=$('softness').value+'%';
 $('modeHint').textContent=description[$('brushMode').value];
}
function memoryUsed(){
 const refs=new Set([state.data,...state.undo,...state.redo].filter(Boolean));
 let bytes=0;for(const value of refs)bytes+=value.byteLength;return bytes;
}
function trimHistory(){
 while(state.undo.length>24)state.undo.shift();
 while(state.redo.length>24)state.redo.shift();
 while(memoryUsed()>128*1024*1024&&(state.undo.length+state.redo.length)>1){
   if(state.undo.length>1)state.undo.shift();else state.redo.shift();
 }
}
let saved = null;
function mayReplace(){
 return !state.data || state.data === saved || confirm('Заменить карту? Несохранённые мазки пропадут.');
}
function updateHistory(){
 document.documentElement.dataset.unsaved=String(state.painting || state.waitingFor==='finish' || state.data!==saved);
 $('undo').disabled=!state.undo.length||state.pending||state.painting;
 $('redo').disabled=!state.redo.length||state.pending||state.painting;
 $('save').disabled=!state.data||state.pending||state.painting;
 if (!state.pending && !state.painting) {
   for (const resolve of idleWaiters) resolve();
   idleWaiters.clear();
 }
}
function preview(message){
 state.preview={width:message.width,height:message.height,rgba:message.rgba};
 drawTile();
}
function drawTile(){
 const canvas=$('tileCanvas'),frame=$('tileFrame'),p=state.preview;
 if(paused||!p)return;
 const w=p.width,h=p.height;canvas.width=w*3;canvas.height=h*3;
 const ctx=canvas.getContext('2d');const stamp=document.createElement('canvas');stamp.width=w;stamp.height=h;
 stamp.getContext('2d').putImageData(new ImageData(p.rgba,w,h),0,0);
 for(let y=0;y<3;y++)for(let x=0;x<3;x++)ctx.drawImage(stamp,x*w,y*h,w,h);
 frame.style.aspectRatio=(w+'/'+h);
 if(state.cursor){
   const o=options(),rx=Math.max(1,o.radius*p.width/state.width),ry=Math.max(1,o.radius*p.height/state.height);
   ctx.beginPath();ctx.ellipse(state.cursor.x*p.width,state.cursor.y*p.height,rx,ry,0,0,Math.PI*2);
   ctx.strokeStyle='#70d2ef';ctx.lineWidth=2;ctx.setLineDash([6,4]);ctx.stroke();ctx.setLineDash([]);
 }
}
async function loadData(input, kind, file = null){
 if (workerStopped) throw workerFailure;
 const workerCopy=input.data.slice();
 const message = await new Promise((resolve, reject) => {
   loadReply = {resolve, reject};
   try {
     worker.postMessage({type:'load',width:input.width,height:input.height,data:workerCopy.buffer},[workerCopy.buffer]);
   } catch (error) {
     loadReply = null;
     reject(error);
   }
 });
 state.width=input.width;state.height=input.height;state.data=input.data;
 saved=state.data;state.undo=[];state.redo=[];state.painting=false;state.last=null;state.cursor=null;
 source = {data: state.data, kind, file};
 lastCaptured = null;
 workerFailure = null;
 preview(message);
 $('fileName').textContent=input.name||'Карта высот';
 $('fileName').title=input.name||'Карта высот';
 $('fileInfo').textContent=input.width+' × '+input.height+' · '+(input.bitDepth||8)+'-bit · правки локально';
 $('repairStatus').textContent='Края карты связаны периодически. Мазок через один край продолжится с противоположного.';
 status('Карта загружена · кисть готова');
 updateHistory();
}
async function readFile(file, kind){
 state.pending=true;updateHistory();status('Читаю '+file.name+'…');
 try{await loadData(await IO.loadImage(file), kind, file)}
 finally{state.pending=false;updateHistory();$('imageFile').value=''}
}
async function loadFile(file){
 if(!file||state.pending)return;
 if(state.painting)await finishStroke();
 if(state.pending||!mayReplace())return;
 try{await readFile(file, 'file')}
 catch(error){status(error.message||String(error),true)}
}
async function demo(kind){
 if(state.pending||state.painting||!mayReplace())return;
 state.pending=true;updateHistory();
 try {
   const width=512,height=512;
   const data=Float32Array.from(C.generateDemo(width,kind),v=>Math.round(v*255)/255);
   await loadData({data,width,height,bitDepth:8,name:kind==='broken'?'Демо — направленный рельеф со швом':'Демо — чистый период'}, 'demo');
 } catch(error) {
   status(error.message||String(error),true);
 } finally {
   state.pending=false;updateHistory();
 }
}
function point(event){
 const rect=$('tileCanvas').getBoundingClientRect();
 return{x:(event.clientX-rect.left)/rect.width*3*state.width,y:(event.clientY-rect.top)/rect.height*3*state.height};
}
function submitDabs(dabs){
 if(!dabs.length||!state.data)return;
 worker.postMessage({type:'dabs',dabs,options:options()});
}
function begin(event){
 if(event.button!==0||!state.data||state.pending||workerStopped)return;
 event.preventDefault();const p=point(event);state.painting=true;state.last=p;state.cursor={x:p.x/state.width,y:p.y/state.height};
 $('tileCanvas').setPointerCapture(event.pointerId);submitDabs([p]);updateHistory();
}
function move(event){
 if(!state.data)return;
 const p=point(event);state.cursor={x:p.x/state.width,y:p.y/state.height};
 if(state.painting&&state.last){
   const dx=p.x-state.last.x,dy=p.y-state.last.y,dist=Math.hypot(dx,dy),brush=options();
   const step=Math.max(1.5,brush.radius*.32),count=Math.min(80,Math.ceil(dist/step)),dabs=[];
   for(let i=1;i<=count;i++){const t=i/count;dabs.push({x:state.last.x+dx*t,y:state.last.y+dy*t})}
   submitDabs(dabs);state.last=p;
 }
 drawTile();
}
function finishStroke(){
 if(!state.painting)return Promise.resolve();
 state.painting=false;state.last=null;state.pending=true;state.waitingFor='finish';updateHistory();status('Заканчиваю мазок…');
 worker.postMessage({type:'finish'});
 return new Promise(resolve=>{state.finishResolve=resolve});
}
function finishData(message){
 const next=new Float32Array(message.data);
 if(message.changed&&state.data){
   state.undo.push(state.data);state.redo=[];state.data=next;trimHistory();
   $('repairStatus').textContent='Мазок применён. Отмена и повтор доступны; файл появится после скачивания PNG.';
 }
 state.pending=false;state.waitingFor=null;state.cursor=null;updateHistory();
 status(message.changed?'Мазок применён':'Карта не изменилась');
 if(state.finishResolve){state.finishResolve();state.finishResolve=null}
}
function restoreFromHistory(from,to){
 if(!from.length||state.pending||state.painting||workerStopped)return;
 to.push(state.data);state.data=from.pop();trimHistory();state.pending=true;state.waitingFor='current';updateHistory();
 const copy=state.data.slice();worker.postMessage({type:'current',width:state.width,height:state.height,data:copy.buffer},[copy.buffer]);
 status('История восстановлена');
}
worker.onmessage=event=>{
 const message=event.data||{};
 if(message.type==='preview'){
   if(message.reason==='load'){
     loadReply?.resolve(message);loadReply=null;return;
   }
   preview(message);
   if(message.reason==='current'&&state.waitingFor==='current'){state.pending=false;state.waitingFor=null;updateHistory()}
   return;
 }
 if(message.type==='finish'){finishData(message);return}
 if(message.type==='error')brushError(message.message);
};
function brushError(message) {
 workerFailure = new Error(message);
 if (loadReply) {
   loadReply.reject(workerFailure);
   loadReply = null;
 } else if (state.waitingFor === 'finish' || state.waitingFor === 'current') {
   state.pending = false;
   state.waitingFor = null;
 }
 state.painting=false;state.last=null;status(message,true);updateHistory();
 if(state.finishResolve){state.finishResolve();state.finishResolve=null}
}
worker.onerror=event=>{workerStopped=true;brushError('Кисть остановилась: '+event.message)};
$('imageFile').addEventListener('change',event=>loadFile(event.target.files[0]));
$('demoBroken').addEventListener('click',()=>demo('broken'));
$('demoClean').addEventListener('click',()=>demo('clean'));
$('brushMode').addEventListener('change',updateLabels);
for(const id of ['radius','strength','softness'])$(id).addEventListener('input',()=>{updateLabels();drawTile()});
$('undo').addEventListener('click',()=>restoreFromHistory(state.undo,state.redo));
$('redo').addEventListener('click',()=>restoreFromHistory(state.redo,state.undo));
$('save').addEventListener('click',async()=>{
 if(!state.data||state.pending||state.painting)return;
 state.pending=true;state.waitingFor='save';updateHistory();status('Сохраняю PNG…');
 try{const blob=await IO.encodePNG(state.data,state.width,state.height,Number($('bitDepth').value));IO.download(blob,'height-tile.png');saved=state.data;status('PNG скачан')}
 catch(error){status(error.message||String(error),true)}
 finally{state.pending=false;state.waitingFor=null;updateHistory()}
});
const tile=$('tileCanvas');
tile.addEventListener('pointerdown',begin);
tile.addEventListener('pointermove',move);
tile.addEventListener('pointerup',event=>{if(tile.hasPointerCapture(event.pointerId))tile.releasePointerCapture(event.pointerId);finishStroke()});
tile.addEventListener('pointercancel',finishStroke);
tile.addEventListener('lostpointercapture',finishStroke);
tile.addEventListener('pointerleave',()=>{if(!state.painting){state.cursor=null;drawTile()}});
tile.addEventListener('contextmenu',event=>event.preventDefault());
window.addEventListener('blur',()=>{if(state.painting)finishStroke()});
updateLabels();updateHistory();
const route = new URLSearchParams(location.search);
if (route.has('card') && route.get('role') === 'maps.height') {
  import('/static/kit/kit.mjs').then(async ({ projectOf }) => {
    const source = await projectOf(route.get('project')).resourceFile('textures');
    if (!source || source.role !== 'maps.height') throw new Error('Проверьте карту высот в карточке.');
    await loadFile(source.file);
  }).catch(e => status(e.message, true));
} else demo('broken');

async function waitForBrush() {
 if (state.painting) await finishStroke();
 while (state.pending) await new Promise(resolve => idleWaiters.add(resolve));
}

window.BBModeExchange = {
 async capture(targetId, mode, previous) {
   await waitForBrush();
   if (workerFailure) throw workerFailure;
   const {data, width, height} = state;
   if (!data || (data === source.data && source.kind !== 'file' && !lastCaptured)) return previous;
   let file = encoded.get(data);
   if (!file) {
     const blob = await IO.encodePNG(data, width, height, 16);
     if (state.data !== data || state.painting || state.pending) return this.capture(targetId, mode, previous);
     file = new File([blob], 'height-tile.png', {type: 'image/png'});
     encoded.set(data, file);
   }
   lastCaptured = file;
   return previous?.maps?.height === file ? previous : {...previous, maps: {...previous?.maps, height: file}};
 },
 async receive(packet) {
   const file = packet?.maps?.height;
   if (!file) return;
   await waitForBrush();
   if (source?.file === file || encoded.get(state.data) === file) return;
   if (state.data && state.data !== saved && !encoded.has(state.data)) {
     throw new Error('В редакторе рельефа есть мазки, которые ещё не переданы.');
   }
   try { await readFile(file, 'exchange'); }
   catch(error) {
     status(error.message||String(error),true);
     throw error;
   }
 },
 pause(hidden) {
   paused = hidden;
   if (hidden) finishStroke();
   else drawTile();
 }
};
})();
