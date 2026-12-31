import * as THREE from '/static/vendor/three/three.module.js';
import { MaskEditor } from './mask-editor.js';
import { blendMasked } from './pixel-ops.js';
import { OrbitControls } from '/static/vendor/three/controls/OrbitControls.js';
import { GLTFLoader } from '/static/vendor/three/loaders/GLTFLoader.js';
import { GLTFExporter } from '/static/vendor/three/exporters/GLTFExporter.js';

const $ = id => document.getElementById(id);
const els = Object.fromEntries([
  'viewport','sceneArea',
  'downloadCapture','downloadMask','importResult',
  'modelName','modelInfo','meshCount','meshStat','uvStat','passesStat','bakeCount','sceneStatus','activity',
  'modelFile','dropzone','demoModel',
  'atlasSize','captureSize','captureResolutionLabel','capturePreviewSize','captureButton','bakeButton','exportButton','undoButton',
  'captureView','resultView','maskOverlay','emptyCapture','emptyResult','resultResolution','captureFrame',
  'brushButton','eraserButton','allMaskButton','clearMaskButton','brushSize','brushVal','fitButton','wireButton','gridButton',
  'helpDialog','helpButton','closeHelp','okHelp','toasts',
].map(id=>[id,$(id)]));

let CAP_RES=1024; const DEPTH_RES=1024; let MASK_RES=512;
let paused=false, redraw, pendingModel, sourceFile;
let editor=null,captureMeta=null,contentVersion=0,requestSerial=0,resultPreview=null;
let savedResultCanvas=null,savedResultNote='';
let scene, renderer, viewerCamera, bakeCamera, controls, modelRoot, depthRT, capRT, maskRT, bakeRT, wire = false, gridOn=false;
let axes, lastResultCanvas = null, captured=false, generating=false;
let bakePasses=0, modelMeshes=[], atlasRecords=[], history=[], paintMode='brush', painting=false;
let capturedCamera = null, capturedSize=1;
let captureSourceImage = null;
const maskCanvas=document.createElement('canvas'); maskCanvas.width=MASK_RES; maskCanvas.height=MASK_RES;
const maskCtx=maskCanvas.getContext('2d',{willReadFrequently:true});
const captureCtx=els.captureView.getContext('2d',{willReadFrequently:true});
const resultCtx=els.resultView.getContext('2d');
const overlayCtx=els.maskOverlay.getContext('2d');

function showToast(message, kind='info') {
  const el=document.createElement('div');el.className='toast'+(kind==='error'?' error':'');el.textContent=message;
  els.toasts.append(el);setTimeout(()=>el.remove(),6500);
}
function status(message){els.sceneStatus.textContent=message;els.activity.lastElementChild.textContent=message;}
document.documentElement.dataset.unsaved='false';
function markUnsaved(){document.documentElement.dataset.unsaved='true';}
function markSaved(){document.documentElement.dataset.unsaved='false';}
function isMesh(mesh){return mesh.isMesh && !!mesh.geometry;}
function hasUV(mesh){return !!mesh.geometry?.attributes?.uv;}
function setBusy(value){generating=value;els.captureButton.disabled=value;els.bakeButton.disabled=value||!lastResultCanvas;}
function resetPending({restoreMask=false,keepCandidate=false,note='Результат от предыдущего выделения. Для применения нужна новая генерация.'}={}){
  if(keepCandidate&&lastResultCanvas){savedResultCanvas=lastResultCanvas;savedResultNote=note;}
  discardResultPreview({restoreMask});lastResultCanvas=null;els.bakeButton.disabled=true;
  if(savedResultCanvas){resultCtx.clearRect(0,0,512,512);resultCtx.drawImage(savedResultCanvas,0,0,512,512);els.emptyResult.classList.add('hidden');els.resultResolution.textContent='Предыдущий PNG';}
  else{els.emptyResult.classList.remove('hidden');els.resultResolution.textContent='—';}
  if($('resultStateNote'))$('resultStateNote').textContent=savedResultCanvas?savedResultNote:'';
  if($('downloadGenerated'))$('downloadGenerated').disabled=!savedResultCanvas;
}
function renderSceneNow(){editor?.updateOverlays();if(renderer?.render&&scene&&viewerCamera){renderer.setRenderTarget(null);renderer.render(scene,viewerCamera);}}
function returnToMaskEditing(){
  if(generating)return;
  // Only a detached preview restores mask visibility; after bake the mask stays hidden until painting or the user enables it.
  if(resultPreview)invalidateCapture({note:'Предпросмотр снят для правки маски. Сгенерированный PNG сохранён ниже, но к новой маске не применяется.'});
  editor.draw();renderSceneNow();
}
function rejectResult(){
  if(generating)return;
  const mode=resultPreview?.resumeMode||'brush';
  resetPending({restoreMask:true,keepCandidate:true,note:'Результат отклонён. PNG можно сохранить; исходная текстура и все мазки оставлены.'});
  editor.setMode(mode==='view'?'brush':mode);editor.setMaskVisible(true);editor.draw();renderSceneNow();
  status('Результат отклонён. Маска видна сразу; мазки и их история сохранены.');
}
function resetHistory(){history=[];bakePasses=0;els.undoButton.disabled=true;syncStats();}
function syncStats(){els.passesStat.textContent=bakePasses;els.bakeCount.textContent=`Запечено слоёв: ${bakePasses}`;els.meshStat.textContent=modelMeshes.length;els.uvStat.textContent=Number(els.atlasSize.value)/1024+'K';}

function initScene(){
  scene=new THREE.Scene();
  renderer=new THREE.WebGLRenderer({antialias:true,alpha:true,preserveDrawingBuffer:false});
  renderer.setPixelRatio(Math.min(window.devicePixelRatio,2));
  renderer.outputColorSpace=THREE.SRGBColorSpace;
  renderer.toneMapping=THREE.NoToneMapping;
  renderer.setClearColor(0x000000,0);
  els.viewport.append(renderer.domElement);
  viewerCamera=new THREE.PerspectiveCamera(39,1,0.015,250);
  viewerCamera.position.set(2,1.5,3.5);
  bakeCamera=new THREE.PerspectiveCamera(39,1,0.015,250);
  controls=new OrbitControls(viewerCamera,renderer.domElement);controls.enableDamping=true;controls.dampingFactor=.075;
  controls.screenSpacePanning=true;
  scene.add(new THREE.HemisphereLight(0xe3f4ff,0x6c8591,2.1));
  const key=new THREE.DirectionalLight(0xffffff,2.6);key.position.set(3,5,4);scene.add(key);
  const fill=new THREE.DirectionalLight(0xa4dbe8,1.1);fill.position.set(-3,0.5,-3);scene.add(fill);
  axes=new THREE.AxesHelper(1.8);axes.visible=false;scene.add(axes);
  depthRT=new THREE.WebGLRenderTarget(DEPTH_RES,DEPTH_RES,{minFilter:THREE.NearestFilter,magFilter:THREE.NearestFilter,depthBuffer:true,stencilBuffer:false});
  depthRT.depthTexture=new THREE.DepthTexture(DEPTH_RES,DEPTH_RES);
  depthRT.depthTexture.format=THREE.DepthFormat;
  depthRT.depthTexture.type=THREE.UnsignedIntType;
  depthRT.depthTexture.minFilter=THREE.NearestFilter;
  depthRT.depthTexture.magFilter=THREE.NearestFilter;
  capRT=new THREE.WebGLRenderTarget(CAP_RES,CAP_RES,{format:THREE.RGBAFormat,type:THREE.UnsignedByteType,depthBuffer:true});
  capRT.texture.colorSpace=THREE.SRGBColorSpace;
  // Masks are data, not sRGB colours: keep their soft alpha linear.
  maskRT=new THREE.WebGLRenderTarget(CAP_RES,CAP_RES,{depthBuffer:true});
  onResize();const observer=new ResizeObserver(onResize);observer.observe(els.viewport);
  redraw=()=>{if(paused)return;requestAnimationFrame(redraw);if(!editor?.drag||editor.drag.type==='pan')controls.update();editor?.updateOverlays();renderer.setRenderTarget(null);renderer.render(scene,viewerCamera);};redraw();
}
function onResize(){if(!renderer)return;const w=els.viewport.clientWidth,h=els.viewport.clientHeight;if(!w||!h)return;renderer.setSize(w,h,false);viewerCamera.aspect=w/h;viewerCamera.updateProjectionMatrix();}
function disposeRecords(){for(const rec of atlasRecords){rec.texture.dispose();}atlasRecords=[];}
function updateModelMaterialsForCapture(active){
  if(!active)return;
  // Unlit capture excludes the separate mask overlay and baked-in lighting.
  const changes=[];
  for(const mesh of modelMeshes){
    changes.push([mesh,mesh.material]);
    const createBasic=mat=>new THREE.MeshBasicMaterial({map:mat.map??null,color:mat.color??0xffffff,
      side:mat.side,alphaTest:mat.alphaTest,transparent:!!mat.transparent,opacity:mat.opacity??1});
    mesh.material=Array.isArray(mesh.material)?mesh.material.map(createBasic):createBasic(mesh.material);
  }
  return ()=>{for(const [mesh,material] of changes){const temp=mesh.material;mesh.material=material;
    for(const m of (Array.isArray(temp)?temp:[temp]))m.dispose();}};
}
function atlasTexture(canvas){
  const texture=new THREE.CanvasTexture(canvas);
  texture.colorSpace=THREE.SRGBColorSpace;
  texture.flipY=false; // glTF UVs address v=0 at image top
  texture.wrapS=THREE.RepeatWrapping;texture.wrapT=THREE.RepeatWrapping;
  texture.anisotropy=renderer?.capabilities?.getMaxAnisotropy?.()||1;
  texture.needsUpdate=true;
  return texture;
}
function makeAtlas(mesh, materialIndex, material, size){
  const canvas=document.createElement('canvas');canvas.width=size;canvas.height=size;
  const ctx=canvas.getContext('2d',{willReadFrequently:true});
  const color=material.color?.clone()||new THREE.Color(1,1,1);
  const srgb=color.clone().convertLinearToSRGB();
  const tint=`rgb(${Math.round(srgb.r*255)},${Math.round(srgb.g*255)},${Math.round(srgb.b*255)})`;
  ctx.fillStyle=tint;ctx.fillRect(0,0,size,size);
  if(material.map?.image){
    try{
      const image=material.map.image;
      ctx.save();
      if(material.map.flipY){ctx.translate(0,size);ctx.scale(1,-1);}
      ctx.drawImage(image,0,0,size,size);
      ctx.restore();
      if(tint!=='rgb(255,255,255)'){
        const d=ctx.getImageData(0,0,size,size);
        for(let i=0;i<d.data.length;i+=4){d.data[i]*=srgb.r;d.data[i+1]*=srgb.g;d.data[i+2]*=srgb.b;}
        ctx.putImageData(d,0,0);
      }
    }catch(e){console.warn('Cannot copy original map:',e);}
  }
  const texture=atlasTexture(canvas);
  const clone=material.clone();clone.map=texture;
  if(clone.color)clone.color.set(0xffffff);
  clone.needsUpdate=true;
  const record={mesh,materialIndex,canvas,ctx,texture,material:clone};atlasRecords.push(record);
  return record;
}
function prepMesh(mesh){
  const materials=Array.isArray(mesh.material)?mesh.material:[mesh.material];
  const newMaterials=materials.map((mat,i)=>{
    if(!mat)return new THREE.MeshStandardMaterial({color:0xffffff});
    return makeAtlas(mesh,i,mat,Number(els.atlasSize.value)).material;
  });
  mesh.material=Array.isArray(mesh.material)?newMaterials:newMaterials[0];
}
function setModel(root,name,file=null,parser=null){
  if(generating)throw Error("Дождитесь завершения генерации");
  // Do not silently flatten unsupported UV channels or texture transforms.
  let unsupported='';root.traverse(m=>{if(!isMesh(m)||!hasUV(m))return;
    for(const mat of (Array.isArray(m.material)?m.material:[m.material])){const t=mat?.map;if(t&&(t.channel!==0||t.offset.x!==0||t.offset.y!==0||t.repeat.x!==1||t.repeat.y!==1||t.rotation!==0||t.matrixAutoUpdate===false))unsupported='UV1/UV2 и трансформации BaseColor пока не поддерживаются. Подготовьте стандартный UV0 без KHR_texture_transform.';}
    const uv=m.geometry.attributes.uv;for(let i=0;i<uv.count;i++)if(uv.getX(i)<-.00001||uv.getY(i)<-.00001||uv.getX(i)>1.00001||uv.getY(i)>1.00001){unsupported='UV за пределами 0…1 / UDIM пока не поддерживается.';break;}
  });
  if(unsupported)throw Error(unsupported);
  let usable=false;
  root.traverse(m=>{if(isMesh(m)&&hasUV(m))usable=true;});
  if(!usable)throw Error('В GLB нет мешей с UV-координатами. Нужна UV-развёртка.');
  if(modelRoot && document.documentElement.dataset.unsaved==='true' &&
    !confirm('Заменить модель? Несохранённые изменения пропадут.'))return false;
  editor?.finishStroke();resetPending();savedResultCanvas=null;savedResultNote='';
  if(modelRoot){scene.remove(modelRoot);disposeRecords();}
  modelRoot=root;scene.add(root);
  modelMeshes=[];let bad=0;
  root.traverse(x=>{if(isMesh(x)){if(hasUV(x)){modelMeshes.push(x);}else bad++;}});
  if(!modelMeshes.length){scene.remove(root);modelRoot=null;showToast('В GLB нет мешей с UV-координатами. Нужна UV-развёртка.','error');return;}
  for(const mesh of modelMeshes){
    const materials = [mesh.material].flat();
    const start = atlasRecords.length;
    prepMesh(mesh);
    atlasRecords.slice(start).forEach(rec=>{ rec.slot=parser?.associations.get(materials[rec.materialIndex])?.materials ?? null; });
  }
  sourceFile=file;lastTransfer=lastRecord=null;
  contentVersion++;editor?.attach(atlasRecords);
  fitModel();markSaved();
  els.modelName.textContent=name;
  els.modelInfo.textContent=bad?`UV есть; без UV пропущено: ${bad}`:'UV развертка обнаружена';
  els.meshCount.textContent=`${modelMeshes.length} MESH`;
  resetHistory();captured=false;els.emptyCapture.classList.remove('hidden');resetPending();
  status(`Загружен ${name}. B — кисть; рисуй на текстуре или модели.`);
  if(bad)showToast(`Пропущено мешей без UV: ${bad}`);
  return true;
}
function demo(){
  const root=new THREE.Group();
  const metal=new THREE.MeshStandardMaterial({color:0x9bc9d4,roughness:.78,metalness:0});
  const g=new THREE.TorusKnotGeometry(.73,.235,168,24,2,3);
  const mesh=new THREE.Mesh(g,metal);mesh.rotation.x=.22;root.add(mesh);
  setModel(root,'Sculpt / Torus Knot');
}
function fitModel(){if(!modelRoot)return;
  modelRoot.updateMatrixWorld(true);
  const box=new THREE.Box3().setFromObject(modelRoot),center=box.getCenter(new THREE.Vector3()),radius=Math.max(box.getSize(new THREE.Vector3()).length()*.5,.25);
  capturedSize=radius;
  controls.target.copy(center);
  viewerCamera.position.copy(center.clone().add(new THREE.Vector3(radius*1.1,radius*.5,radius*2.4)));
  viewerCamera.near=Math.max(.005,radius/500);viewerCamera.far=Math.max(100,radius*30);viewerCamera.updateProjectionMatrix();
  controls.update();
}
async function loadModel(file, transferring=false, mapSlot){
  if(!file)return;
  const job = (async()=>{
    if(!/\.(?:gltf|glb)$/i.test(file.name))throw Error('Поддерживаются файлы GLB/GLTF');
    const gltf=await new GLTFLoader().parseAsync(await new Blob([file]).arrayBuffer(),'');
    if (transferring && mapSlot !== undefined) {
      const slots = new Set();
      gltf.scene.traverse(mesh => {
        if (isMesh(mesh) && hasUV(mesh)) for (const mat of [mesh.material].flat())
          slots.add(gltf.parser.associations.get(mat)?.materials ?? null);
      });
      if (mapSlot == null ? slots.size !== 1 : !slots.has(mapSlot)) throw Error('Уточните материал для карты цвета.');
    }
    if(!setModel(gltf.scene,file.name,file,gltf.parser) && transferring)throw Error('Замена модели отменена.');
  })();
  pendingModel=job;
  try { await job; }
  catch(err){ if(transferring)throw err;showToast('Не удалось загрузить модель: '+err.message,'error'); }
  finally { if(pendingModel===job)pendingModel=null; }
}

function dataFromTarget(target,w,h){
  const pixels=new Uint8Array(w*h*4);
  renderer.readRenderTargetPixels(target,0,0,w,h,pixels);
  const flipped=new Uint8ClampedArray(pixels.length);
  for(let y=0;y<h;y++)flipped.set(pixels.subarray((h-1-y)*w*4,(h-y)*w*4),y*w*4);
  return new ImageData(flipped,w,h);
}
function invalidateCapture({keepCandidate=true,restoreMask=true,note}={}){
  captured=false;captureMeta=null;requestSerial++;resetPending({keepCandidate,restoreMask,note});
  els.emptyCapture.classList.remove('hidden');
}
function capture(){
  if(!modelRoot||generating)return false;
  editor.finishStroke();resetPending({restoreMask:true,keepCandidate:true});
  if(!editor.maskCount()){showToast('Нарисуй маску кистью или выбери весь материал кнопкой ▣.','error');return false;}
  modelRoot.updateMatrixWorld(true);
  CAP_RES=Number(els.captureSize.value);MASK_RES=CAP_RES;
  maskCanvas.width=maskCanvas.height=CAP_RES;
  if(capRT.width!==CAP_RES)capRT.setSize(CAP_RES,CAP_RES);
  if(maskRT.width!==CAP_RES)maskRT.setSize(CAP_RES,CAP_RES);
  const mode=$('editSource').value;
  captureMeta={mode,version:editor.version,content:contentVersion,selected:editor.selected,masks:editor.snapshot()};
  const off=document.createElement('canvas');off.width=off.height=CAP_RES;
  if(mode==='uv'){
    off.getContext('2d').drawImage(editor.active.canvas,0,0,CAP_RES,CAP_RES);
    maskCtx.drawImage(editor.active.mask,0,0,CAP_RES,CAP_RES);
    capturedCamera=null;
  }else{
    // The backend expects a square: keep the current pose, show the square
    // source explicitly in A. Mask and depth use the identical camera.
    bakeCamera.copy(viewerCamera);bakeCamera.aspect=viewerCamera.aspect;
    bakeCamera.updateProjectionMatrix();bakeCamera.updateMatrixWorld(true);
    capturedCamera=bakeCamera.clone();capturedCamera.updateMatrixWorld(true);
    // Capture uses a square camera with matching vertical FOV; preview clearly
    // shows that square source. The mask is rendered through that SAME camera.
    bakeCamera.aspect=1;bakeCamera.updateProjectionMatrix();
    capturedCamera=bakeCamera.clone();capturedCamera.updateMatrixWorld(true);
    const previousTarget=renderer.getRenderTarget(),clr=renderer.getClearColor(new THREE.Color()),alpha=renderer.getClearAlpha();
    const axesVisible=axes.visible;axes.visible=false;
    try{
      editor.suspend(()=>{const restore=updateModelMaterialsForCapture(true);try{
        renderer.setClearColor(0,0);renderer.setRenderTarget(depthRT);renderer.clear();renderer.render(scene,bakeCamera);
        renderer.setRenderTarget(capRT);renderer.clear();renderer.render(scene,bakeCamera);
        off.getContext('2d').putImageData(dataFromTarget(capRT,CAP_RES,CAP_RES),0,0);
      }finally{restore();}});
      editor.withMaskMaterials(()=>{
        renderer.setClearColor(0,0);renderer.setRenderTarget(maskRT);renderer.clear();renderer.render(scene,bakeCamera);
        const m=dataFromTarget(maskRT,CAP_RES,CAP_RES),base=off.getContext('2d').getImageData(0,0,CAP_RES,CAP_RES);
        for(let i=0;i<m.data.length;i+=4){const a=Math.min(m.data[i+3],m.data[i],base.data[i+3]);m.data[i]=m.data[i+1]=m.data[i+2]=255;m.data[i+3]=a;}
        maskCtx.putImageData(m,0,0);
      });
    }finally{renderer.setRenderTarget(previousTarget);renderer.setClearColor(clr,alpha);axes.visible=axesVisible;}
  }
  const md=maskCtx.getImageData(0,0,CAP_RES,CAP_RES).data;let any=false;for(let i=3;i<md.length;i+=4)if(md[i]){any=true;break;}
  if(!any){invalidateCapture();showToast('В этом источнике маска не видна. Поверни модель или выбери источник «Текстура».','error');return false;}
  captureSourceImage=off;captured=true;resetPending();
  captureCtx.clearRect(0,0,512,512);captureCtx.drawImage(off,0,0,512,512);
  els.emptyCapture.classList.add('hidden');renderMaskOverlay();
  status(`Источник ${CAP_RES}px снят без подсветки. Рисование маски аннулирует старый результат.`);return true;
}
function makeSilhouetteMask(data){
  const source=document.createElement('canvas');source.width=CAP_RES;source.height=CAP_RES;
  const ctx=source.getContext('2d');const alphaOnly=ctx.createImageData(CAP_RES,CAP_RES);
  for(let i=0;i<data.data.length;i+=4){alphaOnly.data[i]=255;alphaOnly.data[i+1]=255;alphaOnly.data[i+2]=255;
    alphaOnly.data[i+3]=data.data[i+3]>10?255:0;}
  ctx.putImageData(alphaOnly,0,0);
  maskCtx.clearRect(0,0,MASK_RES,MASK_RES);maskCtx.drawImage(source,0,0,MASK_RES,MASK_RES);
  renderMaskOverlay();
}
function renderMaskOverlay(){
  overlayCtx.clearRect(0,0,512,512);
  if(captured&&captureSourceImage&&editor)editor.drawMaskDisplay(overlayCtx,captureSourceImage,maskCanvas,512,512);
}
function paintAt(evt){if(!captured)return;
  const rect=els.maskOverlay.getBoundingClientRect();
  const x=(evt.clientX-rect.left)*MASK_RES/rect.width;
  const y=(evt.clientY-rect.top)*MASK_RES/rect.height;
  const r=Number(els.brushSize.value)/2;
  maskCtx.save();maskCtx.beginPath();maskCtx.arc(x,y,r,0,Math.PI*2);
  if(paintMode==='eraser'){maskCtx.globalCompositeOperation='destination-out';maskCtx.fillStyle='#fff';}
  else{maskCtx.globalCompositeOperation='source-over';maskCtx.fillStyle='#fff';}
  maskCtx.fill();maskCtx.restore();renderMaskOverlay();
}
async function canvasBlob(canvas){return await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));}
function geometryForMaterial(mesh,materialIndex){
  const geom=mesh.geometry;
  const count=geom.index?geom.index.count:geom.attributes.position.count;
  let groups=geom.groups?.length?geom.groups:[{start:0,count,materialIndex:0}];
  const useAll=!Array.isArray(mesh.material);
  const indices=[];
  for(const group of groups){if(!useAll && group.materialIndex!==materialIndex)continue;
    for(let i=group.start;i+2<Math.min(count,group.start+group.count);i+=3){
      indices.push(geom.index?geom.index.getX(i):i,geom.index?geom.index.getX(i+1):i+1,geom.index?geom.index.getX(i+2):i+2);
    }
  }
  if(!indices.length)return null;
  const points=[],normals=[],uvs=[];
  const p=[new THREE.Vector3(),new THREE.Vector3(),new THREE.Vector3()];
  const edgeA=new THREE.Vector3(),edgeB=new THREE.Vector3(),faceNormal=new THREE.Vector3();
  const uv=geom.attributes.uv;
  for(let i=0;i<indices.length;i+=3){
    for(let k=0;k<3;k++){
      const index=indices[i+k];
      if(typeof mesh.getVertexPosition==='function')mesh.getVertexPosition(index,p[k]);
      else p[k].fromBufferAttribute(geom.attributes.position,index);
      p[k].applyMatrix4(mesh.matrixWorld);
    }
    edgeA.subVectors(p[1],p[0]);edgeB.subVectors(p[2],p[0]);faceNormal.crossVectors(edgeA,edgeB).normalize();
    for(let k=0;k<3;k++){
      points.push(p[k].x,p[k].y,p[k].z);
      normals.push(faceNormal.x,faceNormal.y,faceNormal.z);
      const idx=indices[i+k];uvs.push(uv.getX(idx),uv.getY(idx));
    }
  }
  const result=new THREE.BufferGeometry();
  result.setAttribute('position',new THREE.Float32BufferAttribute(points,3));
  result.setAttribute('normal',new THREE.Float32BufferAttribute(normals,3));
  result.setAttribute('uv',new THREE.Float32BufferAttribute(uvs,2));
  return result;
}
const vert=`
  varying vec3 vPos;
  varying vec3 vNormal;
  void main() {
    vPos = position; vNormal=normal;
    gl_Position=vec4(uv*2.0-1.0,0.,1.);
  }
`;
const frag=`
  uniform sampler2D uImage;
  uniform sampler2D uMask;
  uniform sampler2D uDepth;
  uniform mat4 uView;
  uniform mat4 uProjection;
  uniform vec3 uCamPos;
  uniform float uNear;
  uniform float uFar;
  uniform float uTolerance;
  varying vec3 vPos;
  varying vec3 vNormal;
  void main(){
    vec4 viewPos=uView*vec4(vPos,1.);
    vec4 clip=uProjection*viewPos;
    if(clip.w<=0.)discard;
    vec3 ndc=clip.xyz/clip.w;
    vec2 projUV=ndc.xy*0.5+0.5;
    if(projUV.x<=0.001||projUV.x>=0.999||projUV.y<=0.001||projUV.y>=0.999||ndc.z<-1.||ndc.z>1.)discard;
    float depth=texture2D(uDepth,projUV).r;
    float recordedZ=(uNear*uFar)/(depth*(uFar-uNear)-uFar);
    float pixelDistance=-viewPos.z;
    if(pixelDistance>(-recordedZ)+uTolerance)discard;
    float facing=dot(normalize(vNormal),normalize(uCamPos-vPos));
    if(facing<0.17)discard;
    float mask=texture2D(uMask,projUV).a;
    if(mask<0.015)discard;
    vec3 color=texture2D(uImage,projUV).rgb;
    float confidence=mask*smoothstep(0.17,0.32,facing);
    gl_FragColor=vec4(color,confidence);
  }
`;
/** Project a result into staging images. Never write source atlases here. */
function resultPatches(){
  if(!captureMeta||captureMeta.version!==editor.version||captureMeta.content!==contentVersion||!lastResultCanvas)
    throw new Error('Источник изменился: сними его и получи результат заново.');
  const patches=[];
  function staged(record,bytes,confidence){
    const w=record.canvas.width,h=record.canvas.height;
    const saved=captureMeta.masks.find(m=>m.record===record);
    if(!saved)throw new Error('Материал не найден в сохранённой маске.');
    const before=record.ctx.getImageData(0,0,w,h),mask=saved.mask.getContext('2d').getImageData(0,0,w,h);
    const data=blendMasked(before.data,bytes,mask.data,confidence);
    const c=document.createElement('canvas');c.width=w;c.height=h;
    c.getContext('2d').putImageData(new ImageData(data,w,h),0,0);
    patches.push({record,canvas:c,data});
  }
  if(captureMeta.mode==='uv'){
    const record=atlasRecords[captureMeta.selected];if(!record)throw new Error('Материал изменился.');
    const c=document.createElement('canvas');c.width=record.canvas.width;c.height=record.canvas.height;
    const ctx=c.getContext('2d');ctx.drawImage(lastResultCanvas,0,0,c.width,c.height);
    staged(record,ctx.getImageData(0,0,c.width,c.height).data,false);return patches;
  }
  const atlasSize=Number(els.atlasSize.value);
  const imageTex=new THREE.CanvasTexture(lastResultCanvas);imageTex.flipY=true;imageTex.colorSpace=THREE.NoColorSpace;
  const maskTex=new THREE.CanvasTexture(maskCanvas);maskTex.flipY=true;maskTex.colorSpace=THREE.NoColorSpace;
  if(!bakeRT||bakeRT.width!==atlasSize){bakeRT?.dispose();bakeRT=new THREE.WebGLRenderTarget(atlasSize,atlasSize,
    {format:THREE.RGBAFormat,type:THREE.UnsignedByteType,depthBuffer:false,minFilter:THREE.NearestFilter,magFilter:THREE.NearestFilter});}
  capturedCamera.updateMatrixWorld(true);
  const shader=new THREE.ShaderMaterial({vertexShader:vert,fragmentShader:frag,
    uniforms:{uImage:{value:imageTex},uMask:{value:maskTex},uDepth:{value:depthRT.depthTexture},
      uView:{value:capturedCamera.matrixWorldInverse},uProjection:{value:capturedCamera.projectionMatrix},
      uCamPos:{value:capturedCamera.position},uNear:{value:capturedCamera.near},uFar:{value:capturedCamera.far},
      uTolerance:{value:Math.max(.003,capturedSize*.012)}},side:THREE.DoubleSide,depthTest:false,depthWrite:false,
      transparent:false,blending:THREE.NoBlending,toneMapped:false});
  const oldTarget=renderer.getRenderTarget(),oldColor=renderer.getClearColor(new THREE.Color()).clone(),oldAlpha=renderer.getClearAlpha();
  try{
    for(const record of atlasRecords){
      const saved=captureMeta.masks.find(m=>m.record===record);if(!saved)continue;
      const md=saved.mask.getContext('2d').getImageData(0,0,atlasSize,atlasSize).data;
      let selected=false;for(let i=3;i<md.length;i+=4)if(md[i]){selected=true;break;}if(!selected)continue;
      const geo=geometryForMaterial(record.mesh,record.materialIndex);if(!geo)continue;
      try{
        const uvScene=new THREE.Scene(),mesh=new THREE.Mesh(geo,shader);mesh.frustumCulled=false;uvScene.add(mesh);
        renderer.setRenderTarget(bakeRT);renderer.setClearColor(0,0);renderer.clear();renderer.render(uvScene,new THREE.Camera());
        const data=new Uint8Array(atlasSize*atlasSize*4);renderer.readRenderTargetPixels(bakeRT,0,0,atlasSize,atlasSize,data);
        let any=false;for(let i=3;i<data.length;i+=4)if(data[i]&&md[i]){any=true;break;}
        if(any)staged(record,new Uint8ClampedArray(data.buffer),true);
      }finally{geo.dispose();}
    }
  }finally{renderer.setRenderTarget(oldTarget);renderer.setClearColor(oldColor,oldAlpha);shader.dispose();imageTex.dispose();maskTex.dispose();}
  if(!patches.length)throw new Error('Нет видимых пикселей маски для проекции. Выберите UV-источник или другой ракурс.');
  return patches;
}
function discardResultPreview({restoreMask=false}={}){
  const existed=!!resultPreview;
  if(resultPreview){for(const p of resultPreview.patches){p.record.material.map=p.record.texture;p.record.previewCanvas=null;p.texture?.dispose();}resultPreview=null;}
  if($('resultPreviewBar'))$('resultPreviewBar').hidden=true;
  if(existed&&restoreMask)editor?.setMaskVisible(true);
  editor?.invalidateDisplayTextures();editor?.draw();renderMaskOverlay();renderSceneNow();
}
function showResultPreview(show=true){
  if(!resultPreview)return;
  resultPreview.show=show;
  for(const p of resultPreview.patches){p.record.material.map=show?p.texture:p.record.texture;p.record.previewCanvas=show?p.canvas:null;}
  $('previewBefore').classList.toggle('active',!show);$('previewAfter').classList.toggle('active',show);
  editor.invalidateDisplayTextures();editor.requestDraw();renderSceneNow();
}
function prepareResultPreview(){
  discardResultPreview();
  const patches=resultPatches();
  for(const p of patches){p.texture=new THREE.CanvasTexture(p.canvas);p.texture.colorSpace=THREE.SRGBColorSpace;
    p.texture.flipY=false;p.texture.wrapS=p.record.texture.wrapS;p.texture.wrapT=p.record.texture.wrapT;
    p.texture.anisotropy=renderer?.capabilities?.getMaxAnisotropy?.()||1;}
  resultPreview={patches,version:editor.version,content:contentVersion,show:true,resumeMode:editor.mode};
  editor.setMaskVisible(false);editor.setMode('view');
  $('resultPreviewBar').hidden=false;showResultPreview(true);
}
function setupPreviewUI(){
  const bar=document.createElement('div');bar.id='resultPreviewBar';bar.hidden=true;
  const text=document.createElement('span');text.textContent='Предпросмотр — ещё не применён';bar.append(text);
  for(const [id,title,fn] of [
    ['previewBefore','До',()=>showResultPreview(false)],
    ['previewAfter','Результат',()=>showResultPreview(true)],
    ['previewApply','✓ Применить',bake],
    ['previewEditMask','✎ Править маску',()=>{returnToMaskEditing();editor.setMode('brush');}],
    ['previewDiscard','Отклонить результат',rejectResult]
  ]){const button=document.createElement('button');button.id=id;button.textContent=title;
    button.addEventListener('click',()=>{if(!generating)fn();});bar.append(button);}
  $('sceneArea').querySelector('.edit-toolbar').after(bar);
  const note=document.createElement('p');note.id='resultStateNote';note.setAttribute('role','status');
  const save=document.createElement('button');save.id='downloadGenerated';save.disabled=true;save.textContent='↓ Сгенерированный PNG';
  save.addEventListener('click',()=>{const c=lastResultCanvas||savedResultCanvas;if(c)downloadCanvas(c,'texturelab-generated.png');});
  els.resultView.closest('.preview-frame').after(note,save);
}
function bake(){
  if(generating)return;
  try{
    if(!captureMeta||captureMeta.version!==editor.version||captureMeta.content!==contentVersion)
      throw new Error('Источник изменился: сними его и получи результат заново.');
    if(!resultPreview)prepareResultPreview();
    if(resultPreview.version!==editor.version||resultPreview.content!==contentVersion)throw new Error('Устаревший предпросмотр.');
    const patches=resultPreview.patches;
    const selectedRecord=captureMeta?atlasRecords[captureMeta.selected]:null;
    const primaryRecord=patches.find(p=>p.record===selectedRecord)?.record||patches[patches.length-1]?.record;
    // Stage first, then commit every already-validated atlas. Display is not a commit.
    const snapshot=patches.map(p=>({record:p.record,image:p.record.ctx.getImageData(0,0,p.canvas.width,p.canvas.height)}));
    for(const p of patches){p.record.ctx.putImageData(new ImageData(p.data,p.canvas.width,p.canvas.height),0,0);p.record.texture.needsUpdate=true;}
    history.push(snapshot);if(history.length>3)history.shift();bakePasses++;contentVersion++;
    savedResultCanvas=null;savedResultNote='';invalidateCapture({keepCandidate:false,restoreMask:false});editor.resetMask();
    const primaryIndex=primaryRecord?atlasRecords.indexOf(primaryRecord):-1;
    if(primaryIndex>=0){editor.selected=primaryIndex;$('materialSelect').value=primaryIndex;}
    editor.invalidateDisplayTextures();editor.setMode('view');editor.draw();syncStats();els.undoButton.disabled=false;
    status('Правка применена. Маска очищена; B — новый мазок.');
  }catch(error){showToast(error.message,'error');}
}
function undo(){if(generating)return;const entries=history.pop();if(!entries)return;for(const e of entries){e.record.ctx.putImageData(e.image,0,0);e.record.texture.needsUpdate=true;}
  bakePasses=Math.max(0,bakePasses-1);els.undoButton.disabled=!history.length;contentVersion++;invalidateCapture();editor.invalidateDisplayTextures();editor.draw();syncStats();status('Последнее изменение текстуры отменено.');}
async function doExport(){if(!modelRoot)return;
  if(generating)return;
  editor.finishStroke();
  if(resultPreview){showToast('Сначала примените или отмените предпросмотр. GLB экспортирует принятую текстуру.','error');return;}
  status('Экспорт GLB…');
  try{const exporter=new GLTFExporter();const ab=await exporter.parseAsync(modelRoot,{binary:true,onlyVisible:true,
    embedImages:true,maxTextureSize:Number(els.atlasSize.value)});
    const blob=new Blob([ab],{type:'model/gltf-binary'});const url=URL.createObjectURL(blob);
    const a=document.createElement('a');a.href=url;a.download='texturelab-textured.glb';document.body.appendChild(a);a.click();a.remove();
    setTimeout(()=>URL.revokeObjectURL(url),3000);markSaved();status('Экспортирован texturelab-textured.glb');
  }catch(error){console.error(error);showToast('Экспорт GLB: '+error.message,'error');status('Ошибка экспорта');}
}
function selectPaint(mode){editor.setMode(mode);}
function clearMask(){markUnsaved();editor.clear();}
function handleModelDrop(evt){evt.preventDefault();els.dropzone.classList.remove('dragover');const file=evt.dataTransfer?.files?.[0];if(file)loadModel(file);}
async function acceptResultBlob(blob,message){markUnsaved();
  if(!captured||!captureMeta)throw new Error('Сначала сними источник; его маска и ракурс должны быть зафиксированы.');
  const rev=editor.version,content=contentVersion;
  const bitmap=await createImageBitmap(blob);
  if(bitmap.width<128||bitmap.height<128){bitmap.close();throw new Error('Слишком маленькое изображение.');}
  const c=document.createElement('canvas');c.width=bitmap.width;c.height=bitmap.height;
  c.getContext('2d').drawImage(bitmap,0,0);bitmap.close();
  if(rev!==editor.version||content!==contentVersion||!captured)throw new Error('Источник изменился во время загрузки.');
  lastResultCanvas=c;savedResultCanvas=null;savedResultNote='';
  if($('resultStateNote'))$('resultStateNote').textContent='Предпросмотр. Можно вращать и сравнивать, править маску, принять или отклонить результат.';
  if($('downloadGenerated'))$('downloadGenerated').disabled=false;
  resultCtx.clearRect(0,0,512,512);resultCtx.drawImage(c,0,0,512,512);
  els.emptyResult.classList.add('hidden');els.resultResolution.textContent=`${c.width} × ${c.height}`;
  try{prepareResultPreview();}catch(error){resetPending();throw error;}
  els.bakeButton.disabled=false;status('Результат показан на модели и UV. Вращайте и сравнивайте; «Править маску» вернёт мазки, «Применить» сохранит текстуру.');
}
function downloadCanvas(canvas,name){
  const a=document.createElement('a');a.href=canvas.toDataURL('image/png');a.download=name;
  document.body.appendChild(a);a.click();a.remove();
}
function setupEvents(){
  els.dropzone.addEventListener('click',()=>els.modelFile.click());
  els.dropzone.addEventListener('keydown',evt=>{if(evt.key==='Enter')els.modelFile.click();});
  els.dropzone.addEventListener('dragover',evt=>{evt.preventDefault();els.dropzone.classList.add('dragover');});
  els.dropzone.addEventListener('dragleave',()=>els.dropzone.classList.remove('dragover'));
  els.dropzone.addEventListener('drop',handleModelDrop);
  els.modelFile.addEventListener('change',evt=>loadModel(evt.target.files?.[0]));
  els.demoModel.addEventListener('click',demo);
  els.captureSize.addEventListener('change',()=>{els.captureResolutionLabel.textContent=`${els.captureSize.value} px`;els.capturePreviewSize.textContent=`${els.captureSize.value} × ${els.captureSize.value}`;});
  els.downloadCapture.addEventListener('click',()=>{if(!captured){showToast('Сначала сними ракурс','error');return;}downloadCanvas(captureSourceImage,`texturelab_source_${CAP_RES}.png`);});
  els.downloadMask.addEventListener('click',()=>{if(!captured){showToast('Сначала сними ракурс','error');return;}downloadCanvas(maskCanvas,'texturelab_mask_white_edit.png');});
  els.importResult.addEventListener('change',async evt=>{
    const file=evt.target.files?.[0];if(!file)return;
    try{if(file.size>35*1024*1024)throw new Error('Файл больше 35 МБ');
      await acceptResultBlob(file,'Результат импортирован. Проверь изображение и нажми «Применить к UV».');
      showToast('PNG загружен: сохранён текущий ракурс и маска.');
    }catch(error){showToast(error.message,'error');}finally{evt.target.value='';}
  });
  els.captureButton.addEventListener('click',()=>{markUnsaved();capture();});
  els.bakeButton.addEventListener('click',()=>{markUnsaved();bake();});
  els.undoButton.addEventListener('click',()=>{markUnsaved();undo();});
  els.exportButton.addEventListener('click',doExport);
  els.fitButton.addEventListener('click',fitModel);
  els.wireButton.addEventListener('click',()=>{wire=!wire;for(const mesh of modelMeshes){const mats=Array.isArray(mesh.material)?mesh.material:[mesh.material];for(const mat of mats)mat.wireframe=wire;}});
  els.gridButton.addEventListener('click',()=>{gridOn=!gridOn;axes.visible=gridOn;});
  els.brushSize.addEventListener('input',()=>els.brushVal.textContent=els.brushSize.value);
  els.brushButton.addEventListener('click',()=>selectPaint('brush'));
  els.eraserButton.addEventListener('click',()=>selectPaint('eraser'));
  els.clearMaskButton.addEventListener('click',clearMask);
  els.allMaskButton.addEventListener('click',()=>{markUnsaved();editor.fill();});
  els.helpButton.addEventListener('click',()=>els.helpDialog.showModal());
  els.closeHelp.addEventListener('click',()=>els.helpDialog.close());els.okHelp.addEventListener('click',()=>els.helpDialog.close());
  els.atlasSize.addEventListener('change',()=>{
    if(!modelRoot||!atlasRecords.length){syncStats();return;}
    const previousSize=atlasRecords[0].canvas.width;
    if(!confirm('Изменить разрешение UV-атласа? Атласы будут масштабированы, а история отмены очищена.')){
      els.atlasSize.value=String(previousSize);syncStats();return;
    }
    const newSize=Number(els.atlasSize.value);
    const selected=editor.selected;
    editor.finishStroke();
    resetPending({restoreMask:true});
    const masks=atlasRecords.map(record=>record.mask);
    for(const record of atlasRecords){
      const canvas=document.createElement('canvas');
      canvas.width=canvas.height=newSize;
      const ctx=canvas.getContext('2d',{willReadFrequently:true});
      ctx.drawImage(record.canvas,0,0,newSize,newSize);
      // A resized atlas needs fresh GPU storage. Replacing just .image leaves the old dimensions.
      const texture=atlasTexture(canvas);
      record.material.map=texture;
      record.texture.dispose();
      Object.assign(record,{canvas,ctx,texture});
    }
    markUnsaved();contentVersion++;
    editor.attach(atlasRecords);
    atlasRecords.forEach((record,i)=>{
      record.maskCtx.drawImage(masks[i],0,0,newSize,newSize);
      record.maskTexture.needsUpdate=true;
    });
    editor.selected=selected;
    $('materialSelect').value=String(selected);
    editor.invalidateDisplayTextures();
    editor.draw();
    resetHistory();
    renderSceneNow();
  });
}
function createMaskEditor(){return new MaskEditor({scene,renderer,camera:viewerCamera,controls,axes,getMeshes:()=>modelMeshes,geometryForMaterial,changed:()=>{markUnsaved();invalidateCapture();},isBusy:()=>generating,toast:(message,kind)=>showToast(message,kind),beforeMaskEdit:returnToMaskEditing,redraw:renderSceneNow,displayChanged:renderMaskOverlay,selectionChanged:()=>{if(!resultPreview&&!generating)invalidateCapture();}});}
let lastTransfer, lastVersion, lastRecord;
initScene();
editor=createMaskEditor();
setupPreviewUI();setupEvents();
const params = new URLSearchParams(location.search);
if (params.has('card') && params.has('open')) {
  const { projectOf } = await import('/static/kit/kit.mjs');
  const { readProjectionResource } = await import('/static/kit/resource-input.mjs');
  try {
    const source = await readProjectionResource(projectOf(params.get('project')));
    if (!source) throw new Error('В карточке нет принятой модели');
    await loadModel(new File([source.buffer], source.name, {type: 'model/gltf-binary'}));
  } catch (e) { status(e.message); }
} else demo();

// Preserve the file that the owner supplied, including the rig and animations.
// Capture masks, intermediate previews and undo history belong to this editor.

window.BBModeExchange = {
  pause(hidden) {
    paused = hidden;
    if (!hidden) { onResize(); requestAnimationFrame(redraw); }
  },
  async capture(target, mode, previous) {
    if (pendingModel) await pendingModel;
    if (generating) throw Error('Дождитесь завершения генерации.');
    if (!sourceFile) return previous;
    editor.finishStroke();
    const rec = atlasRecords[editor.selected] || atlasRecords[0];
    const packet = sourceFile === previous?.model ? previous : { model: sourceFile };
    if (lastRecord === rec && contentVersion === lastVersion) return lastTransfer || packet;
    const blob = await canvasBlob(rec.canvas);
    if (!blob) throw Error('Не удалось прочитать карту цвета.');
    const basecolor = new File([blob], 'basecolor.png', {type:'image/png'});
    const maps = rec.slot === packet.material ? { ...packet.maps, basecolor } : { basecolor };
    lastVersion = contentVersion;
    lastRecord = rec;
    return lastTransfer = { ...packet, maps, material: rec.slot, model: sourceFile };
  },
  async receive(packet) {
    if (!packet?.model) return;
    if (packet.uvEdited) throw Error('Развёртка изменилась. Для кисти нужна модель с новой UV.');
    if (pendingModel) await pendingModel;
    const file = packet.maps?.basecolor;
    const bitmap = file && file !== lastTransfer?.maps?.basecolor ? await createImageBitmap(file) : null;
    try {
      if (sourceFile !== packet.model) await loadModel(packet.model, true, file ? packet.material ?? null : undefined);
      const records = atlasRecords.filter(r => packet.material == null || r.slot === packet.material);
      if (bitmap && packet.material == null && new Set(records.map(r => r.slot)).size > 1)
        throw Error('Выберите материал перед передачей карты цвета.');
      if (!records.length) throw Error('Материал модели не найден в редакторе кисти.');
      if (bitmap) {
        for (const rec of records) {
          rec.ctx.clearRect(0,0,rec.canvas.width,rec.canvas.height);
          rec.ctx.drawImage(bitmap,0,0,rec.canvas.width,rec.canvas.height);
          rec.texture.needsUpdate = true;
        }
        contentVersion++;
        invalidateCapture();
        editor.invalidateDisplayTextures();
      }
      lastTransfer = packet;
      lastVersion = contentVersion;
      lastRecord = records[0];
      if (packet.material != null) editor.selected = atlasRecords.indexOf(lastRecord);
      $('materialSelect').value = editor.selected;
      editor.draw();
    } finally { bitmap?.close(); }
  }
};
