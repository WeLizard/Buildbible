import * as THREE from '/static/vendor/three/three.module.js';
import {MaskHistory,alphaFromRGBA,applyMaskDelta} from './mask-history.js';
import {maskDisplayRGBA,patchMaskDisplayShader} from './mask-display.js';

const $ = id => document.getElementById(id);
function canvas(w, h=w) { const c=document.createElement('canvas');c.width=w;c.height=h;return c; }
function cloneCanvas(c) { const x=canvas(c.width,c.height);x.getContext('2d').drawImage(c,0,0);return x; }

/** One canonical UV mask per material. Both viewports edit those exact pixels.
 * The 3D brush is projected into UV triangles on the GPU and depth tested against
 * the whole visible model; no UV line connects unrelated islands across a seam.
 */
export class MaskEditor {
  constructor(api) {
    this.api=api; this.records=[]; this.selected=0;this.mode='view'; this.version=0;
    this.history=new MaskHistory();this.drag=null;this.zoom=1;this.pan={x:0,y:0};
    this.flushFrame=0;this.drawFrame=0;this.strokeDirty=false;this.lastUVPreview=0;
    this.metrics={stamps:0,strokeFrames:0,fullReadbacks:0,previewReadbacks:0};
    this.overlayRoot=new THREE.Group();this.overlayRoot.name='TextureLab mask overlay (not exported)';api.scene.add(this.overlayRoot);
    this.raycaster=new THREE.Raycaster();this.ndc=new THREE.Vector2();
    this.depth=new THREE.WebGLRenderTarget(1024,1024,{minFilter:THREE.NearestFilter,magFilter:THREE.NearestFilter});
    this.depth.depthTexture=new THREE.DepthTexture(1024,1024,THREE.UnsignedIntType);
    this.makeUI(); this.bind();
  }
  makeUI() {
    const area=$('sceneArea'); const pane=document.createElement('div');pane.id='modelPane';
    while(area.firstChild)pane.append(area.firstChild);
    const toolbar=document.createElement('div');toolbar.className='edit-toolbar';
    toolbar.innerHTML=`<div class="edit-tools"><button id="layout3d">3D</button><button id="layoutSplit" class="active">UV | 3D</button><span></span><button id="modeView" class="active">↔ Вид</button><button id="modeBrush">✎ Кисть</button><button id="modeErase">⌫ Ластик</button><button id="maskUndo" title="Отменить последний мазок · Ctrl+Z">↶ Назад</button><button id="maskRedo" title="Вернуть мазок · Ctrl+Shift+Z / Ctrl+Y">↷ Вперёд</button><button id="maskHistoryOpen" title="Показать историю маски">История</button></div><div class="edit-options"><label title="Выбор поверхности модели; это не список слоёв">Объект / материал <select id="materialSelect"></select></label><label><input id="autoMaterial" type="checkbox" checked> Автовыбор</label><label><input id="showMask" type="checkbox" checked> Маска</label><input id="maskOpacity" type="range" min="0.1" max="1" step="0.05" value="0.8" title="Непрозрачность подсветки маски"></div>`;
    const uv=document.createElement('section');uv.id='uvPane';uv.innerHTML=`<header><strong>Текстура / UV</strong><button id="fitUV" title="Вписать текстуру">⛶</button></header><div id="uvArea"><canvas id="uvCanvas"></canvas></div><footer><label><input id="uvGrid" type="checkbox"> Сетка UV</label><span id="uvZoom"></span><button id="saveUV">↓ Текстура</button><button id="saveUVMask">↓ Маска</button></footer>`;
    const divider=document.createElement('div');divider.id='splitHandle';divider.setAttribute('role','separator');divider.setAttribute('aria-label','Ширина панелей');divider.tabIndex=0;
    const panes=document.createElement('div');panes.id='editPanes';panes.append(uv,divider,pane);
    const hint=document.createElement('div');hint.className='edit-footnote';hint.textContent='B — кисть · E — ластик · V — вид · Alt+ЛКМ — камера · Ctrl+Z — маска. Общие/зеркальные UV используют одни пиксели маски.';
    area.append(toolbar,panes,pane.querySelector('.scene-bottom'),pane.querySelector('.floating-actions'),hint);
    const colors=document.createElement('div');colors.className='mask-display-options';
    colors.innerHTML='<label>Подсветка <select id="maskDisplayMode" aria-label="Режим цвета маски"><option value="contrast">Авто-контраст</option><option value="inverse">Инверсия текстуры</option><option value="fixed">Свой цвет</option></select></label><input id="maskColor" aria-label="Цвет маски" title="Выбор своего цвета" type="color" value="#00e5ff"><span id="maskDisplayHint">Подсветка не меняет текстуру и маску</span>';
    toolbar.append(colors);
    const hist=document.createElement('details');hist.id='maskHistoryPanel';
    hist.innerHTML='<summary>История маски <span id="maskHistoryCounter">0 шагов</span></summary><div class="mask-history-buttons"><button id="historyUndo">↶ Назад</button><button id="historyRedo">↷ Вперёд</button></div><ol id="maskHistoryList" aria-label="История мазков"></ol><small id="maskHistoryMemory"></small><p>Один мазок — один шаг. История UV и 3D общая. Текстура отменяется отдельно.</p>';
    $('undoButton').after(hist);
    this.uv=$('uvCanvas');this.ctx=this.uv.getContext('2d');
    this.cursor=document.createElement('div');this.cursor.className='brush-cursor';$('viewport').append(this.cursor);
    const source=document.createElement('label');source.className='field capture-source';source.innerHTML='<span>Что снять</span><select id="editSource"><option value="view">Текущий 3D-ракурс</option><option value="uv">Текстура выбранного материала</option></select>';
    document.querySelector('.editor-options__body').append(source);
    const hard=document.createElement('div');hard.className='brush-slider';hard.innerHTML='<span>Жёсткость</span><input id="brushHardness" type="range" min="0.05" max="1" step="0.05" value="0.85"><strong id="hardnessValue">85%</strong>';
    $('brushSize').closest('.brush-slider').after(hard);
    $('maskOverlay').style.pointerEvents='none';
    document.querySelector('.orbit-note').textContent='B — кисть · E — ластик · V — вид · Alt + ЛКМ — вращение';
    [...$('captureButton').childNodes].find(n=>n.nodeType===Node.TEXT_NODE).textContent=' Снять источник ';
    $('brushSize').max=180;
    new ResizeObserver(()=>this.draw()).observe($('uvArea'));
  }
  bind() {
    $('layout3d').onclick=()=>this.layout(false);$('layoutSplit').onclick=()=>this.layout(true);
    $('modeView').onclick=()=>this.setMode('view');$('modeBrush').onclick=()=>this.setMode('brush');$('modeErase').onclick=()=>this.setMode('eraser');
    $('maskUndo').onclick=()=>this.undo();$('maskRedo').onclick=()=>this.undo(true);
    const visibleButton=$('visibleMaskButton');if(visibleButton)visibleButton.onclick=()=>this.fillVisible();
    $('historyUndo').onclick=()=>this.undo();$('historyRedo').onclick=()=>this.undo(true);
    const options=$('undoButton').closest('.editor-options');
    const wide = matchMedia('(min-width: 960px)');
    options.open = wide.matches;
    wide.addEventListener('change', () => { options.open = wide.matches; });
    $('maskHistoryOpen').onclick=()=>{options.open=true;$('maskHistoryPanel').open=true;$('maskHistoryPanel').scrollIntoView({block:'nearest',behavior:'smooth'});};
    document.addEventListener('keydown',event=>{
      if(event.key!=='Escape'||!options.open||document.querySelector('dialog[open]'))return;
      event.preventDefault();
      $('maskHistoryPanel').open=false;
      options.open=false;options.querySelector(':scope > summary').focus();
    });
    document.addEventListener('pointerdown',event=>{
      if(!wide.matches&&options.open&&!options.contains(event.target)){
        $('maskHistoryPanel').open=false;
        options.open=false;
      }
    });
    $('maskDisplayMode').onchange=()=>this.refreshMaskDisplay();
    $('maskColor').oninput=()=>{$('maskDisplayMode').value='fixed';this.refreshMaskDisplay();};
    $('fitUV').onclick=()=>{this.zoom=1;this.pan={x:0,y:0};this.draw();};
    $('uvGrid').onchange=()=>this.draw();
    $('materialSelect').onchange=()=>{this.finishStroke();this.selected=+$('materialSelect').value;this.zoom=1;this.pan={x:0,y:0};if(this.api.selectionChanged)this.api.selectionChanged();else this.invalidate();this.draw();};
    $('editSource').onchange=()=>this.invalidate();
    $('showMask').onchange=()=>{this.setMaskVisible($('showMask').checked);this.api.displayChanged?.();};
    $('maskOpacity').oninput=()=>{for(const r of this.records)r.overlayMaterial.opacity=+$('maskOpacity').value;this.requestDraw();this.api.displayChanged?.();};
    $('brushHardness').oninput=()=>{$('hardnessValue').textContent=Math.round(+$('brushHardness').value*100)+'%';};
    $('saveUV').onclick=()=>this.download(this.active?.canvas,'texturelab-texture.png');
    $('saveUVMask').onclick=()=>this.download(this.active?.mask,'texturelab-uv-mask.png');
    const handle=$('splitHandle');handle.onpointerdown=e=>{e.preventDefault();handle.setPointerCapture(e.pointerId);};
    handle.onpointermove=e=>{if(!handle.hasPointerCapture(e.pointerId))return;const rect=$('editPanes').getBoundingClientRect();this.ratio((e.clientX-rect.left)/rect.width);};
    handle.onkeydown=e=>{if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();this.ratio((this.splitRatio||.5)+(e.key==='ArrowLeft'?-.05:.05));}};
    const bindPaint=(target,is3d)=>{
      target.addEventListener('contextmenu',e=>e.preventDefault());
      target.addEventListener('pointerdown',e=>this.pointerDown(e,is3d),true);
      target.addEventListener('pointermove',e=>this.pointerMove(e,is3d),true);
      target.addEventListener('pointerleave',()=>{this.cursor.style.display='none';});
      for(const name of ['pointerup','pointercancel','lostpointercapture'])target.addEventListener(name,e=>this.pointerUp(e),true);
    };
    bindPaint(this.api.renderer.domElement,true);bindPaint(this.uv,false);
    this.uv.addEventListener('wheel',e=>{e.preventDefault();const p=this.uvPoint(e);const old=this.transform();this.zoom=Math.max(.2,Math.min(16,this.zoom*Math.exp(-e.deltaY*.001)));const n=this.transform();this.pan.x+=p.x*(old.scale-n.scale)+old.x-n.x;this.pan.y+=p.y*(old.scale-n.scale)+old.y-n.y;this.draw();},{passive:false});
    document.addEventListener('keydown',e=>{if(/INPUT|TEXTAREA|SELECT/.test(e.target.tagName)||e.target.isContentEditable)return;
      if((e.ctrlKey||e.metaKey)&&['z','y'].includes(e.key.toLowerCase())){if(document.querySelector('dialog[open]'))return;e.preventDefault();this.undo(e.shiftKey||e.key.toLowerCase()==='y');return;}
      if(e.ctrlKey||e.metaKey)return;
      const m={b:'brush',e:'eraser',v:'view'}[e.key.toLowerCase()];if(m){e.preventDefault();this.setMode(m);}
      if(e.key==='['||e.key===']'){$('brushSize').value=Math.max(5,Math.min(180,+$('brushSize').value+(e.key==='['?-5:5)));$('brushVal').textContent=$('brushSize').value;}
    });
  }
  layout(split){$('editPanes').classList.toggle('single-view',!split);$('layoutSplit').classList.toggle('active',split);$('layout3d').classList.toggle('active',!split);this.draw();}
  ratio(x){this.splitRatio=Math.max(.2,Math.min(.8,x));$('editPanes').style.setProperty('--uv-width',this.splitRatio*100+'%');this.draw();}
  get active(){return this.records[this.selected];}
  setMode(mode){this.finishStroke();if(mode!=='view'&&!this.api.isBusy())this.api.beforeMaskEdit?.();this.mode=mode;for(const [id,m] of [['modeView','view'],['modeBrush','brush'],['modeErase','eraser'],['brushButton','brush'],['eraserButton','eraser']])$(id).classList.toggle('active',m===mode);this.api.controls.mouseButtons.LEFT=mode==='view'?THREE.MOUSE.ROTATE:null;this.cursor.style.display='none';this.uv.style.cursor=mode==='view'?'grab':'crosshair';}
  attach(records){
    this.finishStroke();
    for(const child of [...this.overlayRoot.children])this.overlayRoot.remove(child);
    for(const r of this.records){r.maskTexture?.dispose();r.overlayMaterial?.dispose();r.paintGeometry?.dispose();r.paintGeometry=null;r.paintGeometryKey=null;r.uvPath=null;}
    this.records=records;this.selected=0;this.history.reset();this.zoom=1;this.pan={x:0,y:0};
    const select=$('materialSelect');select.replaceChildren();
    records.forEach((r,i)=>{
      r.mask=canvas(r.canvas.width,r.canvas.height);r.maskCtx=r.mask.getContext('2d',{willReadFrequently:true});
      r.maskTexture=new THREE.CanvasTexture(r.mask);r.maskTexture.flipY=false;r.maskTexture.colorSpace=THREE.NoColorSpace;r.maskTexture.generateMipmaps=false;r.maskTexture.minFilter=THREE.LinearFilter;
      r.overlayMaterial=new THREE.MeshBasicMaterial({color:0xffffff,map:r.maskTexture,transparent:true,opacity:+$('maskOpacity').value,depthTest:true,depthWrite:false,side:r.material.side,polygonOffset:true,polygonOffsetFactor:-2,polygonOffsetUnits:-2,toneMapped:false});
      r.displayUniforms={tlBase:{value:r.texture||r.maskTexture},tlMode:{value:0},tlFixed:{value:new Float32Array([0,229/255,1])}};
      r.overlayMaterial.onBeforeCompile=shader=>patchMaskDisplayShader(shader,r.displayUniforms);
      r.overlayMaterial.customProgramCacheKey=()=> 'texturelab-mask-display-v032';
      const opt=document.createElement('option');opt.value=i;opt.textContent=`${r.mesh.name||'Меш '+(i+1)} · материал ${r.materialIndex}`;select.append(opt);
    });
    // One overlay per mesh, preserving morph/skin state and material groups.
    for(const mesh of this.api.getMeshes()){
      const recs=records.filter(r=>r.mesh===mesh);if(!recs.length)continue;
      const overlay=mesh.clone(false);overlay.name='mask-preview';overlay.material=Array.isArray(mesh.material)?mesh.material.map((m,j)=>recs.find(r=>r.materialIndex===j)?.overlayMaterial||new THREE.MeshBasicMaterial({visible:false})):recs[0].overlayMaterial;
      overlay.matrixAutoUpdate=false;overlay.renderOrder=3;overlay.userData.original=mesh;this.overlayRoot.add(overlay);
    }
    this.refreshMaskDisplay();this.updateOverlays();this.invalidate();this.draw();this.syncButtons();
  }
  updateOverlays(){for(const r of this.records)if(r.displayUniforms)r.displayUniforms.tlBase.value=r.material.map||r.texture||r.maskTexture;for(const child of this.overlayRoot.children){const m=child.userData.original;m.updateWorldMatrix(true,false);child.matrix.copy(m.matrixWorld);child.matrixWorldNeedsUpdate=true;child.visible=m.visible;if(m.morphTargetInfluences)child.morphTargetInfluences=m.morphTargetInfluences;}}
  suspend(fn){const v=this.overlayRoot.visible;this.overlayRoot.visible=false;try{return fn();}finally{this.overlayRoot.visible=v;}}
  invalidate(){this.version++;this.api.changed();}
  requestDraw(){if(!this.drawFrame)this.drawFrame=requestAnimationFrame(()=>{this.drawFrame=0;this.draw();});}
  setMaskVisible(value){$('showMask').checked=!!value;this.overlayRoot.visible=!!value;this.requestDraw();}
  refreshMaskDisplay(){
    const mode=$('maskDisplayMode').value,color=$('maskColor').value;
    const rgb=[1,3,5].map(i=>parseInt(color.slice(i,i+2),16)/255);
    for(const r of this.records){r.tintCache=null;if(r.displayUniforms){r.displayUniforms.tlMode.value={contrast:0,inverse:1,fixed:2}[mode];r.displayUniforms.tlFixed.value.set(rgb);}}
    this.requestDraw();this.api.displayChanged?.();
  }
  invalidateDisplayTextures(){for(const r of this.records)r.tintCache=null;this.updateOverlays();this.requestDraw();}
  displayField(r){
    const base=r.previewCanvas||r.canvas,mode=$('maskDisplayMode').value,color=$('maskColor').value;
    const revision=r.texture?.version;
    if(r.tintCache?.base===base&&r.tintCache.mode===mode&&r.tintCache.color===color&&r.tintCache.revision===revision)return r.tintCache.canvas;
    // Compute colour only on texture/preview/settings changes, never per dab.
    for(const other of this.records)if(other!==r)other.tintCache=null;
    const w=base.width,h=base.height,c=canvas(w,h),ctx=c.getContext('2d');
    ctx.drawImage(base,0,0,w,h);const data=ctx.getImageData(0,0,w,h);
    ctx.putImageData(new ImageData(maskDisplayRGBA(data.data,mode,color),w,h),0,0);
    r.tintCache={base,mode,color,revision,canvas:c};return c;
  }
  /** Same display rule for UV and the source thumbnail; no atlas read per dab. */
  drawMaskDisplay(ctx,base,mask,w,h){
    ctx.clearRect(0,0,w,h);if(!$('showMask').checked)return;
    const c=canvas(w,h),cc=c.getContext('2d');cc.drawImage(base,0,0,w,h);
    const d=cc.getImageData(0,0,w,h);cc.putImageData(new ImageData(maskDisplayRGBA(d.data,$('maskDisplayMode').value,$('maskColor').value),w,h),0,0);
    cc.globalCompositeOperation='destination-in';cc.drawImage(mask,0,0,w,h);
    ctx.save();ctx.globalAlpha=+$('maskOpacity').value;ctx.drawImage(c,0,0);ctx.restore();
  }
  touch(r){r.maskTexture.needsUpdate=true;this.invalidate();this.requestDraw();}
  queueStroke(){this.strokeDirty=true;if(!this.flushFrame)this.flushFrame=requestAnimationFrame(()=>{this.flushFrame=0;this.flushStroke();});}
  flushStroke(){
    if(!this.strokeDirty||!this.active)return;
    this.strokeDirty=false;this.metrics.strokeFrames++;
    if(this.drag?.type==='3d')this.renderStroke();
    else this.active.maskTexture.needsUpdate=true;
    this.requestDraw();
  }
  finishStroke(){
    if(this.flushFrame){cancelAnimationFrame(this.flushFrame);this.flushFrame=0;}
    if(!this.drag)return;
    this.flushStroke();
    if(this.drag.type==='3d'&&this.composedTarget&&this.active){
      const r=this.active,w=r.mask.width,h=r.mask.height;
      if(!this.commitBytes||this.commitBytes.length!==w*h*4)this.commitBytes=new Uint8Array(w*h*4);
      // Exactly ONE full-resolution GPU read per stroke, never per pointer event.
      this.api.renderer.readRenderTargetPixels(this.composedTarget,0,0,w,h,this.commitBytes);
      this.metrics.fullReadbacks++;
      r.maskCtx.putImageData(new ImageData(new Uint8ClampedArray(this.commitBytes.buffer),w,h),0,0);
      r.maskTexture.needsUpdate=true;r.overlayMaterial.map=r.maskTexture;r.liveMask=null;
    }
    this.drag=null;this.api.controls.enabled=true;this.commitHistory();this.requestDraw();
  }
  remember(label=null,surface=null){
    const r=this.active;if(!r)return;
    this.history.begin(r,r.mask.width,r.mask.height,alphaFromRGBA(r.maskCtx.getImageData(0,0,r.mask.width,r.mask.height).data),{
      label:label||(this.mode==='eraser'?'Ластик':'Кисть'),surface:surface||'UV',
      material:`${r.mesh.name||'Меш'} · материал ${r.materialIndex}`,size:+$('brushSize').value});
  }
  commitHistory(){const r=this.history.pending?.record;if(!r)return;
    this.history.commit(alphaFromRGBA(r.maskCtx.getImageData(0,0,r.mask.width,r.mask.height).data));this.syncButtons();}
  get undoStack(){return this.history.entries.slice(0,this.history.cursor);}
  get redoStack(){return this.history.entries.slice(this.history.cursor);}
  undo(redo=false){if(this.api.isBusy())return;this.finishStroke();if(redo?!this.history.canRedo:!this.history.canUndo)return;
    this.goToHistory(this.history.cursor+(redo?1:-1));}
  goToHistory(index){
    if(this.api.isBusy())return;this.finishStroke();if(index===this.history.cursor)return;
    const buffers=new Map();
    const changed=this.history.moveTo(index,(entry,forward)=>{
      const r=entry.record;let image=buffers.get(r);
      if(!image){image=r.maskCtx.getImageData(0,0,r.mask.width,r.mask.height);buffers.set(r,image);}
      applyMaskDelta(image.data,r.mask.width,r.mask.height,entry,forward);
    });
    for(const [r,image] of buffers){r.maskCtx.putImageData(image,0,0);r.liveMask=null;r.overlayMaterial.map=r.maskTexture;r.maskTexture.needsUpdate=true;}
    const r=changed.at(-1);if(r){this.selected=this.records.indexOf(r);$('materialSelect').value=this.selected;}
    this.invalidate();this.setMaskVisible(true);this.syncButtons();this.draw();this.api.redraw?.();
  }
  syncButtons(){
    for(const id of ['maskUndo','historyUndo'])$(id).disabled=!this.history.canUndo;
    for(const id of ['maskRedo','historyRedo'])$(id).disabled=!this.history.canRedo;
    const list=$('maskHistoryList'),scroll=list.scrollTop;list.replaceChildren();
    const row=(title,index,entry)=>{
      const li=document.createElement('li'),button=document.createElement('button');button.type='button';button.textContent=title;
      button.dataset.position=index;button.classList.toggle('current',index===this.history.cursor);
      button.classList.toggle('future',index>this.history.cursor);if(index===this.history.cursor)button.setAttribute('aria-current','step');
      if(entry)button.title=`${entry.meta.material}; ${entry.meta.size} px`;
      button.onclick=()=>this.goToHistory(index);li.append(button);list.append(li);
    };
    row(this.history.dropped?'Начало доступной истории':'Исходная маска',0);
    this.history.entries.forEach((entry,i)=>row(`${i+1}. ${entry.meta.label} · ${entry.meta.surface}`,i+1,entry));
    list.scrollTop=scroll;$('maskHistoryCounter').textContent=`${this.history.cursor} / ${this.history.entries.length}`;
    $('maskHistoryMemory').textContent=`${(this.history.bytes/1048576).toFixed(1)} / 64 МБ · до 128 действий`+(this.history.dropped?` · ранних шагов удалено: ${this.history.dropped}`:'');
  }
  clear(){if(!this.active||this.api.isBusy())return;this.finishStroke();this.remember('Очистить маску','UV + 3D');this.active.maskCtx.clearRect(0,0,this.active.mask.width,this.active.mask.height);this.commitHistory();this.touch(this.active);this.setMaskVisible(true);}
  resetMask(){this.finishStroke();for(const r of this.records){r.maskCtx.clearRect(0,0,r.mask.width,r.mask.height);r.liveMask=null;r.maskTexture.needsUpdate=true;r.overlayMaterial.map=r.maskTexture;}this.history.reset();this.version++;this.setMaskVisible(false);this.syncButtons();this.draw();this.api.redraw?.();}
  fill(){if(!this.active||this.api.isBusy())return;this.finishStroke();this.remember('Выделить всё','UV + 3D');this.active.maskCtx.fillStyle='#fff';this.active.maskCtx.fillRect(0,0,this.active.mask.width,this.active.mask.height);this.commitHistory();this.touch(this.active);this.setMaskVisible(true);}
  fillVisible(){
    if(!this.active||this.api.isBusy())return false;
    if($('editPanes').classList.contains('single-view')){
      this.api.toast?.('Переключись на «UV | 3D» или «3D», чтобы взять видимое с ракурса.','error');
      return false;
    }
    this.finishStroke();
    const r=this.active;
    this.remember('Видимое','3D');
    r.maskCtx.clearRect(0,0,r.mask.width,r.mask.height);r.liveMask=null;r.maskTexture.needsUpdate=true;
    this.prepare3D();
    const ctx=this.screenStroke.getContext('2d');
    ctx.save();ctx.fillStyle='#fff';ctx.fillRect(0,0,this.screenStroke.width,this.screenStroke.height);ctx.restore();
    this.strokeTexture.needsUpdate=true;
    const previousMode=this.mode;this.mode='brush';this.strokeDirty=false;this.drag={type:'3d',x:0,y:0};
    try{this.renderStroke();}finally{this.mode=previousMode;}
    this.finishStroke();
    this.invalidate();this.setMaskVisible(true);this.syncButtons();this.draw();this.api.redraw?.();
    const d=r.maskCtx.getImageData(0,0,r.mask.width,r.mask.height).data;
    let any=false;for(let i=3;i<d.length;i+=4)if(d[i]){any=true;break;}
    if(!any){this.undo();this.api.toast?.('В текущем ракурсе выбранный материал не виден.','error');return false;}
    return true;
  }
  transform(){const r=this.active,w=$('uvArea').clientWidth,h=$('uvArea').clientHeight;if(!r)return {x:0,y:0,scale:1};const scale=Math.min((w-24)/r.canvas.width,(h-24)/r.canvas.height)*this.zoom;return{x:(w-r.canvas.width*scale)/2+this.pan.x,y:(h-r.canvas.height*scale)/2+this.pan.y,scale};}
  uvPoint(e){const rect=this.uv.getBoundingClientRect(),t=this.transform();return{x:(e.clientX-rect.left-t.x)/t.scale,y:(e.clientY-rect.top-t.y)/t.scale};}
  draw(){
    const w=$('uvArea').clientWidth,h=$('uvArea').clientHeight;if(!w||!h)return;
    const dpr=Math.min(devicePixelRatio,2),pw=Math.round(w*dpr),ph=Math.round(h*dpr);
    if(this.uv.width!==pw||this.uv.height!==ph){this.uv.width=pw;this.uv.height=ph;}
    const ctx=this.ctx;ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,w,h);
    const r=this.active;if(!r)return;const t=this.transform();
    ctx.save();ctx.translate(t.x,t.y);ctx.scale(t.scale,t.scale);ctx.drawImage(r.previewCanvas||r.canvas,0,0);ctx.restore();
    // Tint only a viewport-sized canvas, not the full 2K/4K atlas for every dab.
    if($('showMask').checked){
      if(!this.tint||this.tint.width!==pw||this.tint.height!==ph)this.tint=canvas(pw,ph);
      const tc=this.tint.getContext('2d');tc.setTransform(1,0,0,1,0,0);tc.clearRect(0,0,pw,ph);
      tc.globalCompositeOperation='source-over';tc.setTransform(dpr*t.scale,0,0,dpr*t.scale,dpr*t.x,dpr*t.y);
      tc.drawImage(this.displayField(r),0,0,r.canvas.width,r.canvas.height);
      tc.globalCompositeOperation='destination-in';tc.drawImage(r.liveMask||r.mask,0,0,r.mask.width,r.mask.height);
      tc.globalCompositeOperation='source-over';tc.setTransform(1,0,0,1,0,0);
      ctx.save();ctx.globalAlpha=+$('maskOpacity').value;ctx.drawImage(this.tint,0,0,w,h);ctx.restore();
    }
    if($('uvGrid').checked){
      if(!r.uvPath){
        r.uvPath=new Path2D();const g=r.mesh.geometry,uv=g.attributes.uv,index=g.index,count=index?index.count:uv.count;let visited=0;
        for(const group of g.groups.length?g.groups:[{start:0,count,materialIndex:0}]){
          if(Array.isArray(r.mesh.material)&&group.materialIndex!==r.materialIndex)continue;
          for(let j=group.start;j+2<Math.min(count,group.start+group.count)&&visited<120000;j+=3,visited++){
            for(let k=0;k<3;k++){const n=index?index.getX(j+k):j+k,x=uv.getX(n)*r.canvas.width,y=uv.getY(n)*r.canvas.height;k?r.uvPath.lineTo(x,y):r.uvPath.moveTo(x,y);}r.uvPath.closePath();
          }
        }
      }
      ctx.save();ctx.translate(t.x,t.y);ctx.scale(t.scale,t.scale);ctx.strokeStyle='rgba(190,255,243,.55)';ctx.lineWidth=.7/t.scale;ctx.stroke(r.uvPath);ctx.restore();
    }
    $('uvZoom').textContent=Math.round(t.scale*100)+'%';
  }
  hit(e){const r=this.api.renderer.domElement.getBoundingClientRect();this.ndc.set((e.clientX-r.left)/r.width*2-1,-(e.clientY-r.top)/r.height*2+1);this.api.scene.updateMatrixWorld(true);this.raycaster.setFromCamera(this.ndc,this.api.camera);return this.raycaster.intersectObjects(this.api.getMeshes(),false)[0];}
  pointerDown(e,is3d){if(this.api.isBusy()||!this.active)return;if(is3d&&(this.mode==='view'||e.altKey||e.button!==0)){if(e.altKey)this.api.controls.mouseButtons.LEFT=THREE.MOUSE.ROTATE;return;}
    e.preventDefault();e.stopImmediatePropagation();e.currentTarget.setPointerCapture(e.pointerId);
    if(!is3d&&(this.mode==='view'||e.altKey||e.button!==0)){this.drag={type:'pan',x:e.clientX,y:e.clientY};return;}
    if(is3d){const hit=this.hit(e);if(!hit)return;const idx=this.records.findIndex(r=>r.mesh===hit.object&&r.materialIndex===(Array.isArray(hit.object.material)?hit.face.materialIndex:0));if(idx<0)return;if($('autoMaterial').checked){this.selected=idx;$('materialSelect').value=idx;this.draw();}else if(idx!==this.selected)return;}
    this.invalidate();this.setMaskVisible(true);this.remember(null,is3d?'3D':'UV');this.drag={type:is3d?'3d':'uv',x:e.clientX,y:e.clientY};this.api.controls.enabled=false;
    if(is3d)this.prepare3D();this.paint(e.clientX,e.clientY,is3d);
  }
  pointerMove(e,is3d){if(is3d){const rect=this.api.renderer.domElement.getBoundingClientRect();this.cursor.style.display=this.mode!=='view'&&!e.altKey?'block':'none';this.cursor.style.width=this.cursor.style.height=$('brushSize').value+'px';this.cursor.style.left=(e.clientX-rect.left)+'px';this.cursor.style.top=(e.clientY-rect.top)+'px';}
    if(!this.drag)return;if(is3d!==(this.drag.type==='3d')&&this.drag.type!=='pan')return;e.preventDefault();e.stopImmediatePropagation();if(this.drag.type==='pan'){this.pan.x+=e.clientX-this.drag.x;this.pan.y+=e.clientY-this.drag.y;this.drag.x=e.clientX;this.drag.y=e.clientY;this.draw();return;}
    const d=Math.hypot(e.clientX-this.drag.x,e.clientY-this.drag.y),step=Math.max(2,+$('brushSize').value/5),n=Math.min(64,Math.max(1,Math.ceil(d/step)));for(let i=1;i<=n;i++)this.paint(this.drag.x+(e.clientX-this.drag.x)*i/n,this.drag.y+(e.clientY-this.drag.y)*i/n,is3d);this.drag.x=e.clientX;this.drag.y=e.clientY;
  }
  pointerUp(e){this.finishStroke();this.api.controls.mouseButtons.LEFT=this.mode==='view'?THREE.MOUSE.ROTATE:null;}
  paint(clientX,clientY,is3d){const r=this.active;if(!r)return;if(is3d){this.stamp3D(clientX,clientY);return;}const p=this.uvPoint({clientX,clientY}),t=this.transform(),radius=+$('brushSize').value/2/t.scale,ctx=r.maskCtx;ctx.save();ctx.globalCompositeOperation=this.mode==='eraser'?'destination-out':'source-over';const hard=+$('brushHardness').value;const grad=ctx.createRadialGradient(p.x,p.y,radius*hard*.999,p.x,p.y,radius);grad.addColorStop(0,'rgba(255,255,255,1)');grad.addColorStop(1,'rgba(255,255,255,0)');ctx.fillStyle=grad;ctx.beginPath();ctx.arc(p.x,p.y,radius,0,Math.PI*2);ctx.fill();ctx.restore();this.metrics.stamps++;this.queueStroke();}
  prepare3D(){
    const a=this.api,r=this.active;r.mesh.updateWorldMatrix(true,false);r.mesh.skeleton?.update();
    const g=r.mesh.geometry;
    const key=JSON.stringify([g.uuid,g.attributes.position.version,g.attributes.uv.version,g.index?.version,
      r.mesh.matrixWorld.elements,r.mesh.morphTargetInfluences,Array.from(r.mesh.skeleton?.boneMatrices||[])]);
    if(r.paintGeometryKey!==key){r.paintGeometry?.dispose();r.paintGeometry=a.geometryForMaterial(r.mesh,r.materialIndex);r.paintGeometryKey=key;}
    this.brushGeometry=r.paintGeometry;this.brushCamera=a.camera.clone();this.brushCamera.updateMatrixWorld(true);
    const rect=a.renderer.domElement.getBoundingClientRect();this.viewRect=rect;
    const w=Math.max(1,Math.round(Math.min(1024,rect.width))),h=Math.max(1,Math.round(w*rect.height/rect.width));
    this.depth.setSize(w,h);
    if(!this.screenStroke||this.screenStroke.width!==w||this.screenStroke.height!==h){
      this.strokeTexture?.dispose();this.screenStroke=canvas(w,h);this.strokeTexture=new THREE.CanvasTexture(this.screenStroke);
      this.strokeTexture.flipY=true;this.strokeTexture.colorSpace=THREE.NoColorSpace;this.strokeTexture.generateMipmaps=false;this.strokeTexture.minFilter=THREE.LinearFilter;
    }
    this.screenStroke.getContext('2d').clearRect(0,0,w,h);this.strokeTexture.needsUpdate=true;
    const target=a.renderer.getRenderTarget();
    this.suspend(()=>{const vis=a.axes.visible;a.axes.visible=false;const mats=this.records.map(r=>[r.material,r.material.wireframe]);mats.forEach(([m])=>m.wireframe=false);
      try{a.renderer.setRenderTarget(this.depth);a.renderer.clear();a.renderer.render(a.scene,this.brushCamera);}
      finally{a.renderer.setRenderTarget(target);a.axes.visible=vis;mats.forEach(([m,v])=>m.wireframe=v);}
    });
    if(!this.stampTarget||this.stampTarget.width!==r.mask.width||this.stampTarget.height!==r.mask.height){
      this.stampTarget?.dispose();this.composedTarget?.dispose();
      const opts={depthBuffer:false,minFilter:THREE.LinearFilter,magFilter:THREE.LinearFilter};
      this.stampTarget=new THREE.WebGLRenderTarget(r.mask.width,r.mask.height,opts);
      this.composedTarget=new THREE.WebGLRenderTarget(r.mask.width,r.mask.height,opts);
    }
    this.lastUVPreview=-Infinity;r.liveMask=null;
  }
  stamp3D(x,y){
    if(!this.brushGeometry)return;
    // Accumulate all mouse samples cheaply in screen space. GPU projection is
    // executed once per animation frame, not once per interpolated brush dab.
    const rect=this.viewRect,k=this.screenStroke.width/rect.width,ctx=this.screenStroke.getContext('2d');
    const px=(x-rect.left)*k,py=(y-rect.top)*k,rad=+$('brushSize').value*.5*k,hard=+$('brushHardness').value;
    const grad=ctx.createRadialGradient(px,py,rad*hard*.999,px,py,rad);
    grad.addColorStop(0,'rgba(255,255,255,1)');grad.addColorStop(1,'rgba(255,255,255,0)');
    ctx.fillStyle=grad;ctx.beginPath();ctx.arc(px,py,rad,0,Math.PI*2);ctx.fill();
    this.metrics.stamps++;this.queueStroke();
  }
  renderStroke(){
    const a=this.api,r=this.active;if(!this.brushGeometry)return;
    if(!this.brushMaterial){
      this.brushMaterial=new THREE.ShaderMaterial({
        vertexShader:`varying vec3 p; void main(){p=position;gl_Position=vec4(uv*2.-1.,0.,1.);}`,
        fragmentShader:`precision highp float; varying vec3 p;uniform mat4 view,proj;uniform sampler2D dep,stroke;uniform float nearP,farP;
          void main(){vec4 v=view*vec4(p,1.);vec4 c=proj*v;if(c.w<=0.)discard;vec3 n=c.xyz/c.w;vec2 q=n.xy*.5+.5;
          if(q.x<0.||q.x>1.||q.y<0.||q.y>1.||n.z< -1.||n.z>1.)discard;
          float z=texture2D(dep,q).r;float zview=nearP*farP/(z*(farP-nearP)-farP);
          if(-v.z> -zview+max(.0005,(-v.z)*.0003))discard;
          float alpha=texture2D(stroke,q).a;if(alpha<=0.)discard;gl_FragColor=vec4(1.,1.,1.,alpha);}`,
        uniforms:{view:{value:null},proj:{value:null},dep:{value:null},stroke:{value:null},nearP:{value:0},farP:{value:1}},
        side:THREE.DoubleSide,depthTest:false,depthWrite:false,transparent:true,
        blending:THREE.CustomBlending,blendEquation:THREE.MaxEquation,blendSrc:THREE.OneFactor,blendDst:THREE.OneFactor,
        toneMapped:false});
      this.brushScene=new THREE.Scene();this.brushMesh=new THREE.Mesh(this.brushGeometry,this.brushMaterial);this.brushMesh.frustumCulled=false;this.brushScene.add(this.brushMesh);
      this.flatCamera=new THREE.Camera();this.flatScene=new THREE.Scene();
      this.flatMaterial=new THREE.ShaderMaterial({
        vertexShader:`varying vec2 q;void main(){q=uv;gl_Position=vec4(position.xy,0.,1.);}`,
        fragmentShader:`precision highp float;varying vec2 q;uniform sampler2D base,ink;uniform float erase,copyOnly;
          void main(){float a=texture2D(base,q).a;if(copyOnly<.5){float b=texture2D(ink,q).a;a=erase>.5?a*(1.-b):a+(1.-a)*b;}gl_FragColor=vec4(1.,1.,1.,a);}`,
        uniforms:{base:{value:null},ink:{value:null},erase:{value:0},copyOnly:{value:0}},depthTest:false,depthWrite:false,blending:THREE.NoBlending,toneMapped:false});
      this.flatMesh=new THREE.Mesh(new THREE.PlaneGeometry(2,2),this.flatMaterial);this.flatMesh.frustumCulled=false;this.flatScene.add(this.flatMesh);
    }
    this.brushMesh.geometry=this.brushGeometry;this.strokeTexture.needsUpdate=true;
    const u=this.brushMaterial.uniforms;u.view.value=this.brushCamera.matrixWorldInverse;u.proj.value=this.brushCamera.projectionMatrix;
    u.dep.value=this.depth.depthTexture;u.stroke.value=this.strokeTexture;u.nearP.value=this.brushCamera.near;u.farP.value=this.brushCamera.far;
    const renderer=a.renderer,target=renderer.getRenderTarget(),color=renderer.getClearColor(new THREE.Color()),alpha=renderer.getClearAlpha();
    try{
      renderer.setClearColor(0,0);renderer.setRenderTarget(this.stampTarget);renderer.clear();renderer.render(this.brushScene,this.flatCamera);
      const f=this.flatMaterial.uniforms;f.base.value=r.maskTexture;f.ink.value=this.stampTarget.texture;f.erase.value=this.mode==='eraser'?1:0;f.copyOnly.value=0;
      renderer.setRenderTarget(this.composedTarget);renderer.clear();renderer.render(this.flatScene,this.flatCamera);
      r.overlayMaterial.map=this.composedTarget.texture;
      // UV live view is a bounded low-resolution preview. Final mask resolution
      // is unchanged. Read at most 10 previews/s; never a full atlas while dragging.
      const now=performance.now();
      if(!$('editPanes').classList.contains('single-view')&&now-this.lastUVPreview>=100){
        const w=Math.min(384,r.mask.width),h=Math.max(1,Math.round(w*r.mask.height/r.mask.width));
        if(!this.previewTarget||this.previewTarget.width!==w||this.previewTarget.height!==h){
          this.previewTarget?.dispose();this.previewTarget=new THREE.WebGLRenderTarget(w,h,{depthBuffer:false});
          this.previewBytes=new Uint8Array(w*h*4);this.previewCanvas=canvas(w,h);
        }
        f.base.value=this.composedTarget.texture;f.copyOnly.value=1;
        renderer.setRenderTarget(this.previewTarget);renderer.clear();renderer.render(this.flatScene,this.flatCamera);
        renderer.readRenderTargetPixels(this.previewTarget,0,0,w,h,this.previewBytes);this.metrics.previewReadbacks++;
        this.previewCanvas.getContext('2d').putImageData(new ImageData(new Uint8ClampedArray(this.previewBytes.buffer),w,h),0,0);
        r.liveMask=this.previewCanvas;this.lastUVPreview=now;
      }
    }finally{renderer.setRenderTarget(target);renderer.setClearColor(color,alpha);}
  }
  withMaskMaterials(fn){
    this.finishStroke();const changes=[];
    for(const mesh of this.api.getMeshes()){
      const mats=Array.isArray(mesh.material)?mesh.material:[mesh.material];changes.push([mesh,mesh.material]);
      const replacements=mats.map((m,j)=>{
        const r=this.records.find(r=>r.mesh===mesh&&r.materialIndex===j);
        const material=new THREE.MeshBasicMaterial({color:r?0xffffff:0x000000,map:r?.maskTexture||null,side:m.side,
          transparent:false,blending:THREE.NoBlending,depthWrite:true,toneMapped:false});
        if(r){
          // Export alpha as grayscale. An opaque basic material otherwise turns
          // white RGB in a fully transparent texel into a falsely selected pixel.
          material.onBeforeCompile=shader=>{shader.fragmentShader=shader.fragmentShader.replace(
            '#include <map_fragment>','#include <map_fragment>\ndiffuseColor.rgb = vec3(diffuseColor.a); diffuseColor.a = 1.0;');};
          material.customProgramCacheKey=()=> 'texturelab-mask-alpha-v031';
        }
        return material;
      });
      mesh.material=Array.isArray(mesh.material)?replacements:replacements[0];
    }
    try{return this.suspend(fn);}finally{for(const [m,orig] of changes){const now=Array.isArray(m.material)?m.material:[m.material];m.material=orig;now.forEach(v=>v.dispose());}}
  }
  snapshot(){return this.records.map(r=>({record:r,mask:cloneCanvas(r.mask)}));}
  maskCount(){return this.records.reduce((total,r)=>{const d=r.maskCtx.getImageData(0,0,r.mask.width,r.mask.height).data;for(let i=3;i<d.length;i+=4)if(d[i])total++;return total;},0);}
  download(c,name){if(!c)return;const a=document.createElement('a');a.download=name;a.href=c.toDataURL('image/png');a.click();}
}
