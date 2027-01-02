
const $=id=>document.getElementById(id);
const TABS=[['COL','Цвет'],['NRM','Нормаль'],['HEIGHT','Высота'],['AO','AO'],['ROUGH','Шероховатость'],['LIT','Свет']];
let schema=null,recipe=null,maps={},tab='LIT',inflight=false,timer=0,colorTarget=null;
let hist=[],future=[],histTimer=0;
let savedRecipe = '', selectedRecipe = '';
let paused = false, explicitRecipe = false, initialRecipe = '', recipeLoading = null, recipeLoadError = null;
let fullRender = null, published = null, renderedMaps = {};
let incoming = {color: null, height: null, heightRecipe: null};
const uploads = new Set();
const EXCHANGE_MAPS = {COL: 'basecolor', NRM: 'normal', HEIGHT: 'height', AO: 'ao', ROUGH: 'roughness'};
function rememberRecipe() {
  clearTimeout(histTimer);
  const state = JSON.stringify(recipe);
  if (state !== hist.at(-1)) {
    hist.push(state);
    if (hist.length > 200) hist.shift();
    future = [];
  }
  document.documentElement.dataset.unsaved = String(state !== savedRecipe);
}
let renderWhenVisible=false, ready=false, initialFailed=false, retryPreview=null;

const PAGE_QUERY=new URLSearchParams(location.search);
const PROJECT_ID=PAGE_QUERY.get("project")||PAGE_QUERY.get("project_id")||"";
function apiPath(path){const url=new URL(path,location.href);if(url.pathname.startsWith("/api/"))url.pathname=url.pathname.replace("/api/","/api/editor/tileforge/");if(PROJECT_ID)url.searchParams.set("project_id",PROJECT_ID);return url.pathname+url.search}
async function api(path,body){const r=await fetch(apiPath(path),body?{method:'POST',headers:{'Content-Type':'application/json','X-TileForge':'1'},body:JSON.stringify(body)}:{cache:'no-store'});const j=await r.json();if(!r.ok||j.error)throw new Error(j.error||j.detail||('HTTP '+r.status));return j}
function status(text) {
  $('status').textContent = text;
  $('status').title = text;
}
const compact = matchMedia('(max-width: 780px)');
function syncPanels() {
  $('sourcePanel').open = !compact.matches;
  $('modelPanel').open = !compact.matches;
}
compact.addEventListener('change', syncPanels);
syncPanels();

function pageVisible() {
  if (paused || document.visibilityState !== 'visible') return false;
  if (ready && compact.matches && document.documentElement.dataset.tileforgePane === 'parameters') return false;
  const box = $(ready ? 'workspace' : 'startup').getBoundingClientRect();
  return box.width > 0 && box.height > 0;
}
function resumeRender() {
  if (renderWhenVisible && pageVisible()) { renderWhenVisible = false; render(); }
}
document.documentElement.dataset.tileforgePane = 'material';
document.querySelectorAll('[data-mobile-pane]').forEach(button => button.addEventListener('click', () => {
  document.documentElement.dataset.tileforgePane = button.dataset.mobilePane;
  document.querySelectorAll('[data-mobile-pane]').forEach(item => item.setAttribute('aria-pressed', String(item === button)));
  if (button.dataset.mobilePane === 'material') {
    redrawOverlay();
    resumeRender();
  }
}));

function startupError(error) {
  const box = $('startup');
  box.dataset.state = 'error';
  box.setAttribute('aria-busy', 'false');
  $('startupStatus').textContent = 'Не удалось подготовить плитку. ' + error.message;
  $('startupRetry').hidden = false;
}
function previewError(error, retry = () => render()) {
  if (!ready) {
    startupError(error);
    initialFailed = true;
    return;
  }
  retryPreview = retry;
  $('previewRetry').hidden = false;
  $('previewRetry').parentElement.dataset.state = 'error';
  status('Предпросмотр не обновился. ' + error.message);
}
function loading(note) {
  $('repeatPanel').setAttribute('aria-busy', 'true');
  $('previewRetry').hidden = true;
  delete $('previewRetry').parentElement.dataset.state;
  status(note);
}
$('previewRetry').onclick = () => retryPreview?.();

function el(tag,attrs={},...kids){const e=document.createElement(tag);for(const[k,v]of Object.entries(attrs)){if(k==='on')for(const[ev,f]of Object.entries(v))e.addEventListener(ev,f);else if(k in e)e[k]=v;else e.setAttribute(k,v)}e.append(...kids);return e}

function sectionValue(sec,key){return sec==='layout'?recipe.layout[key]:(recipe[sec]||{})[key]}
function setValue(sec,key,val){if(sec==='layout')recipe.layout[key]=val;else{(recipe[sec]=recipe[sec]||{})[key]=val}changed()}

function control(sec,p){
  const v=sectionValue(sec,p.key)??p.default;
  if(p.type==='range'){
    const rng=el('input',{type:'range',min:p.min,max:p.max,step:p.step,value:v});
    const num=el('input',{type:'number',min:p.min,max:p.max,step:p.step,value:v});
    const set=x=>{x=Math.min(p.max,Math.max(p.min,Number(x)));rng.value=x;num.value=x;setValue(sec,p.key,x)};
    rng.addEventListener('input',()=>set(rng.value));num.addEventListener('change',()=>set(num.value));
    const lab=el('label',{title:'Двойной щелчок — значение по умолчанию ('+p.default+')',on:{dblclick:()=>set(p.default)}},p.label);
    return el('div',{className:'row'},lab,rng,num);
  }
  if(p.type==='color'){
    const c=el('input',{type:'color',value:v});const t=el('input',{type:'text',value:v,size:8});
    const row=el('div',{className:'row color'},c,el('div',{},el('div',{className:'hint'},p.label),t));
    const set=x=>{if(!/^#[0-9a-fA-F]{6}$/.test(x))return;c.value=x;t.value=x;setValue(sec,p.key,x)};
    c.addEventListener('input',()=>set(c.value));t.addEventListener('change',()=>set(t.value));
    const focus=()=>{document.querySelectorAll('.row.color').forEach(r=>r.classList.remove('focus'));row.classList.add('focus');colorTarget={sec,key:p.key,set}};
    c.addEventListener('focus',focus);t.addEventListener('focus',focus);row.addEventListener('click',focus);
    return row;
  }
  if(p.type==='bool'){const b=el('input',{type:'checkbox',checked:!!v});b.addEventListener('change',()=>{setValue(sec,p.key,b.checked);buildPanel()});return el('div',{className:'row bool'},b,el('label',{},p.label))}
  if(p.type==='text'){const t=el('input',{type:'text',value:v??''});t.style.width='100%';t.addEventListener('change',()=>setValue(sec,p.key,t.value.trim()));return el('div',{className:'row sel'},el('label',{},p.label),t)}
  if(p.type==='select'){const s=el('select');for(const[k,l]of Object.entries(p.options))s.append(el('option',{value:k,textContent:l,selected:k===v}));s.addEventListener('change',()=>{setValue(sec,p.key,s.value);buildPanel()});return el('div',{className:'row sel'},el('label',{},p.label),s)}
}

function visible(sec){if(!sec.show)return true;return Object.entries(sec.show).every(([k,v])=>(recipe.surface||{})[k]===v)}
function shown(p,vals){if(!p.show)return true;return Object.entries(p.show).every(([k,v])=>{const x=vals[k];return Array.isArray(v)?v.map(String).includes(String(x)):String(v)===String(x)})}
function vals(sec,params){const o={};for(const q of params){const v=sectionValue(sec,q.key);o[q.key]=v===undefined?q.default:v}return o}

function buildPanel(){
  const open=new Set([...document.querySelectorAll('#panel details[open]')].map(d=>d.dataset.k));
  const panel=$('panel');panel.replaceChildren(panel.querySelector('.tf-recipe-options'));
  const lay=schema.layouts[recipe.layout.type];
  const d0=el('details',{open:true});d0.dataset.k='layout';d0.append(el('summary',{},'Каркас: '+lay.title));
  const lv=vals('layout',lay.params);for(const p of lay.params)if(shown(p,lv))d0.append(control('layout',p));panel.append(d0);
  for(const[k,sec]of Object.entries(schema.sections)){
    if(!visible(sec))continue;
    const d=el('details',{open:open.size?open.has(k):!sec.closed});d.dataset.k=k;d.append(el('summary',{},sec.title));
    const sv=vals(k,sec.params);for(const p of sec.params)if(shown(p,sv))d.append(control(k,p));panel.append(d);
  }
  $('name').value=recipe.name||'';$('metres').value=recipe.metres||2;$('layoutSel').value=recipe.layout.type;$('layoutSel').title=lay.title;$('picture').value=recipe.picture||'';
  redrawOverlay();
  showSource();
}

function sourceView() {
  const src = recipe?.picture || recipe?.source;
  if (incoming.color) return {url: incoming.color.url, label: 'Из другого режима: ' + incoming.color.file.name};
  return src ? {
    url: apiPath('/api/source?src=' + encodeURIComponent(src)),
    label: (recipe.picture ? 'Входная картинка: ' : 'Для сравнения: ') + src.split('/').pop()
  } : null;
}

function showSource() {
  const source = sourceView();
  $('src').style.backgroundImage = source ? 'url(' + JSON.stringify(source.url) + ')' : 'none';
  $('drop').classList.toggle('hide', !!source);
  $('picClear').disabled = !recipe?.picture;
  $('srcHint').textContent = source
    ? source.label + ' · повтор 2×2. Щелчок берёт цвет для выбранного поля.'
    : 'Можно добавить картинку для раскладки или сравнения.';
}

function recipeState() {
  return JSON.stringify(recipe);
}

function transferHeight(key) {
  return incoming.height && (incoming.heightRecipe === null || incoming.heightRecipe === key)
    ? incoming.height : null;
}

function showBuildHeight(key) {
  const height = transferHeight(key);
  const note = $('buildHeightNote');
  note.hidden = !height;
  note.textContent = height?.canBuild
    ? 'Высота из рельефа войдёт в ZIP. Остальные карты — из рецепта.'
    : 'Высота из другого режима показана для сравнения. ZIP содержит карты рецепта.';
}

function previewMaps(key) {
  const height = transferHeight(key);
  const heightTab = $('tabs').querySelector('[data-map="HEIGHT"]');
  if (heightTab) heightTab.title = height ? 'Высота из другого режима' : 'Высота из рецепта';
  maps = height ? {...renderedMaps, HEIGHT: height.url} : renderedMaps;
  showBuildHeight(key);
}

function requestFull(key, size) {
  if (fullRender?.key === key && fullRender.size === size) return fullRender.result;
  const request = {key, size, result: api('/api/render', {recipe: JSON.parse(key), size, height_bits: 16})};
  fullRender = request;
  request.result.catch(() => { if (fullRender === request) fullRender = null; });
  return request.result;
}

function changed(){
  document.documentElement.dataset.unsaved='true';
  showBuildHeight(recipeState());
  clearTimeout(histTimer);
  histTimer = setTimeout(rememberRecipe, 400);
  // while a slider moves: a quick draft without edge smoothing; a moment after the last change: the clean render
  clearTimeout(timer);timer=setTimeout(()=>render(true),90);
  clearTimeout(refineTimer);refineTimer=setTimeout(()=>render(false),650);
}
let refineTimer=0,pendingMode='';
async function render(draft = false) {
  if (!recipe || initialFailed) return;
  if (!pageVisible()) { renderWhenVisible = true; return; }
  if (draft && String(recipe.maps?.aa ?? '2') === '1') draft = false;
  if (inflight) { pendingMode = pendingMode === 'full' || !draft ? 'full' : 'draft'; return; }
  inflight = true;
  pendingMode = '';
  loading(draft ? 'Готовлю черновик…' : 'Обновляю предпросмотр…');
  const key = recipeState(), size = Number($('psize').value);
  const isCurrent = () => recipeState() === key && Number($('psize').value) === size;
  try {
    const result = draft
      ? await api('/api/render', {recipe: {...recipe, maps: {...recipe.maps, aa: '1'}}, size})
      : await requestFull(key, size);
    if (!isCurrent()) return;
    if (!result.maps?.COL) throw new Error('В ответе нет карты цвета.');
    renderedMaps = result.maps;
    previewMaps(key);
    await draw();
    if (!isCurrent()) return;
    kGrid = result.grid || null;
    const axis = {x:' слева направо', y:' сверху вниз'}[result.axes] || '';
    const seam = $('seam');
    const cells = Object.entries(result.seam || {}).map(([key, value]) => el('span', {}, key + ' ',
      el('b', {className: value >= 99.5 ? 'bad' : 'ok'}, String(value))));
    seam.title = 'Ранг шага на краю среди соседних шагов. От 99,5 заметен шов.';
    seam.replaceChildren('Стык' + axis + ': ', ...cells.flatMap((cell, index) => index ? [' · ', cell] : [cell]),
      ' · ' + result.ms + ' мс', result.info ? ' · ' + result.info : '', draft ? ' · черновик' : '');
    if (!ready) {
      ready = true;
      $('workspace').hidden = false;
      $('startup').setAttribute('aria-busy', 'false');
      $('startup').hidden = true;
    }
    redrawOverlay();
    if (window.v3Maps) v3Maps(maps);
    status('Готово');
  } catch (error) {
    if (isCurrent()) previewError(error);
  } finally {
    inflight = false;
    $('repeatPanel').setAttribute('aria-busy', 'false');
    if (pendingMode) {
      const next = pendingMode;
      pendingMode = '';
      render(next === 'draft');
    }
  }
}

function setPreviewImage(url) {
  const preview = $('preview'), repeats = Number($('rep').value);
  preview.style.backgroundImage = 'url(' + JSON.stringify(url) + ')';
  preview.style.backgroundSize = `${100/repeats}% ${100/repeats}%`;
}
const imgCache = new Map();
function loadImg(url) {
  if (!url) return Promise.reject(new Error('Не получен файл карты.'));
  if (!imgCache.has(url)) {
    const image = new Image();
    image.src = url;
    imgCache.set(url, image.decode().then(() => image).catch(() => {
      imgCache.delete(url);
      throw new Error('Не удалось прочитать изображение.');
    }));
    if (imgCache.size > 12) imgCache.delete(imgCache.keys().next().value);
  }
  return imgCache.get(url);
}

let drawRevision = 0;
async function draw() {
  if (!maps.COL) return;
  const rev = ++drawRevision, selected = tab;
  if (selected !== 'LIT') {
    const url = maps[selected];
    await loadImg(url);
    if (rev === drawRevision) setPreviewImage(url);
    return;
  }
  const [c,nm,ao] = await Promise.all([loadImg(maps.COL),loadImg(maps.NRM),loadImg(maps.AO)]);
  if (rev !== drawRevision) return;
  const w=c.width,h=c.height,cv=document.createElement('canvas');cv.width=w;cv.height=h;const x=cv.getContext('2d');
  const get=im=>{x.drawImage(im,0,0);return x.getImageData(0,0,w,h).data};
  const C=get(c),N=get(nm),A=get(ao);const out=x.createImageData(w,h),O=out.data;
  const az=$('laz').value*Math.PI/180,el_=$('lel').value*Math.PI/180;
  const L=[Math.cos(el_)*Math.cos(az),Math.cos(el_)*Math.sin(az),Math.sin(el_)];
  for(let i=0;i<C.length;i+=4){
    const nx=N[i]/127.5-1,ny=N[i+1]/127.5-1,nz=N[i+2]/127.5-1;
    const d=Math.max(0,nx*L[0]+ny*L[1]+nz*L[2]);const a=A[i]/255;const k=(0.38+0.85*d)*a;
    O[i]=Math.min(255,C[i]*k);O[i+1]=Math.min(255,C[i+1]*k);O[i+2]=Math.min(255,C[i+2]*k);O[i+3]=255}
  x.putImageData(out,0,0);setPreviewImage(cv.toDataURL());
}

function drawCurrent() { draw().catch(error => previewError(error)); }
function fillTabs() {
  const tabs = $('tabs');
  if (tabs.children.length) {
    for (const button of tabs.children) {
      const on = button.dataset.map === tab;
      button.classList.toggle('active', on);
      button.setAttribute('aria-pressed', String(on));
    }
    return;
  }
  for (const [key,label] of TABS) {
    const button = el('button', {type: 'button', textContent: label, className: key === tab ? 'active' : '',
      'data-map': key, 'aria-pressed': String(key === tab)});
    button.onclick = () => { tab = key; fillTabs(); drawCurrent(); };
    tabs.append(button);
  }
}
let recipeRequest = 0;
function selectRecipe(name, explicit = false) {
  const loading = loadRecipe(name, explicit);
  recipeLoading = loading;
  loading.finally(() => { if (recipeLoading === loading) recipeLoading = null; });
  return loading;
}

async function loadRecipe(name, explicit) {
  const request = ++recipeRequest;
  recipeLoadError = null;
  try {
    const result = await api('/api/recipe?name=' + encodeURIComponent(name));
    if (request !== recipeRequest) return;
    if (!schema.layouts[result.layout?.type]) throw new Error('Каркас рецепта недоступен.');
    clearTimeout(histTimer);
    recipe = result;
    selectedRecipe = name;
    $('recipeSel').value = name;
    hist = [JSON.stringify(recipe)];
    future = [];
    if (explicit) explicitRecipe = true;
    else initialRecipe = hist[0];
    if (incoming.height && incoming.heightRecipe === null) incoming.heightRecipe = hist[0];
    buildPanel();
    savedRecipe = name.startsWith('new:') ? '' : hist[0];
    document.documentElement.dataset.unsaved = String(!savedRecipe);
    await render();
  } catch (error) {
    if (request === recipeRequest) {
      recipeLoadError = error;
      $('recipeSel').value = selectedRecipe;
      previewError(error, () => chooseRecipe(name));
    }
  }
}

const GROUPS=['Плитка','Дерево','Камень и кирпич','Мозаика и орнамент','Природа','Методы и опыты'];
function fillRecipes(list,current){const s=$('recipeSel');s.replaceChildren();          // recipes by group, under their titles
  const by=new Map(GROUPS.map(g=>[g,[]])),seen={};
  for(const r of list){const g=r.group||'Мои рецепты';if(!by.has(g))by.set(g,[]);by.get(g).push(r);const t=r.title||r.name;seen[t]=(seen[t]||0)+1}
  for(const[g,rs]of by){if(!rs.length)continue;const og=el('optgroup',{label:g});
    rs.sort((a,b)=>(a.title||a.name).localeCompare(b.title||b.name,'ru'));
    for(const r of rs){const t=r.title||r.name;og.append(el('option',{value:r.name,title:r.name,textContent:seen[t]>1&&r.title?t+' · '+r.name:t,selected:r.name===current}))}
    s.append(og)}
  const nw=el('optgroup',{label:'Новый рецепт по каркасу'});
  for(const k of Object.keys(schema.layouts))nw.append(el('option',{value:'new:'+k,textContent:'+ '+schema.layouts[k].title}));s.append(nw)}

async function init(){
  const j=await api('/api/schema');schema=j.schema;
  $('dGroup').replaceChildren(...Object.entries(schema.draw.groups).map(([k,t])=>el('option',{value:k,textContent:t})));
  $('dStyle').replaceChildren(...Object.entries(schema.draw.styles).map(([k,t])=>el('option',{value:k,textContent:t})));
  $('layoutSel').replaceChildren(...Object.entries(schema.layouts).map(([k,v])=>el('option',{value:k,textContent:v.title})));
  fillRecipes(j.recipes);fillTabs();
  const first=new URLSearchParams(location.search).get('r')||(j.recipes[0]?j.recipes[0].name:'new:grid');
  $('save').disabled=!PROJECT_ID;$('build').disabled=!PROJECT_ID;
  $('recipeSel').value=first;await selectRecipe(first, PAGE_QUERY.has('r'));
}
function chooseRecipe(name) {
  if (document.documentElement.dataset.unsaved === 'true' &&
      !confirm('Сменить рецепт? Несохранённые изменения пропадут.')) {
    $('recipeSel').value = selectedRecipe;
    return;
  }
  selectRecipe(name, true);
}
$('recipeSel').onchange = e => chooseRecipe(e.target.value);
$('layoutSel').onchange=e=>{const t=e.target.value;const lay={type:t};for(const p of schema.layouts[t].params)lay[p.key]=p.default;recipe.layout=lay;buildPanel();changed()};
$('name').onchange=e=>{recipe.name=e.target.value.trim();changed()};
$('picture').onchange=e=>setPicture(e.target.value.trim().replace(/\\/g,'/'));
$('metres').onchange=e=>{recipe.metres=Number(e.target.value);changed()};
$('rep').onchange=()=>{drawCurrent();redrawOverlay()};$('psize').onchange=()=>render();$('laz').oninput=drawCurrent;$('lel').oninput=drawCurrent;
function recipeStatus(text) { $('recipeStatus').textContent = text; }
async function save() {
  if (!ready) return;
  if (!PROJECT_ID) { recipeStatus('Выбери проект, чтобы сохранить рецепт'); return; }
  recipe.name = $('name').value.trim() || 'material';
  const state = JSON.stringify(recipe), request = recipeRequest;
  try {
    const result = await api('/api/save', {recipe});
    if (request !== recipeRequest) return;
    selectedRecipe = JSON.parse(state).name;
    fillRecipes(result.recipes, selectedRecipe);
    savedRecipe = state;
    rememberRecipe();
    recipeStatus('Сохранено: ' + result.saved);
  } catch (error) {
    recipeStatus('Ошибка: ' + error.message);
  }
}
$('save').onclick=save;
function encodeHeight(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(',', 2)[1]);
    reader.onerror = () => reject(new Error('Не удалось прочитать карту высот.'));
    reader.readAsDataURL(file);
  });
}
$('build').onclick = async () => {
  if (!PROJECT_ID) { recipeStatus('Выбери проект, чтобы сохранить сборку'); return; }
  const size = Number($('bsize').value), key = recipeState();
  const height = transferHeight(key), payload = {recipe: JSON.parse(key), size};
  recipeStatus(`Собираю ${size >= 1024 ? size / 1024 + 'K' : size}…`);
  try {
    if (height?.canBuild) payload.height_png = await encodeHeight(height.file);
    const r = await api('/api/build', payload);
    const link = new URL(r.zip, location.href);
    link.searchParams.set('project_id', PROJECT_ID);
    $('buildOut').replaceChildren(el('span', {textContent: `Собрано за ${r.seconds} с. `}),
      el('a', {href: link.pathname + link.search, textContent: 'Скачать PBR ZIP'}));
    recipeStatus('Собрано: ' + r.name);
  } catch (error) {
    recipeStatus('Ошибка: ' + error.message);
  }
};
function restoreRecipe(state) {
  recipe = JSON.parse(state);
  document.documentElement.dataset.unsaved = String(state !== savedRecipe);
  buildPanel();
  render();
}
function undo() {
  rememberRecipe();
  if (hist.length < 2) return;
  future.push(hist.pop());
  restoreRecipe(hist.at(-1));
}
function redo() {
  rememberRecipe();
  if (!future.length) return;
  hist.push(future.pop());
  restoreRecipe(hist.at(-1));
}
$('undo').onclick=undo;$('redo').onclick=redo;
document.addEventListener('keydown',e=>{if(!ready||!(e.ctrlKey||e.metaKey))return;const k=e.code;if(k==='KeyS'){e.preventDefault();save()}else if(k==='KeyZ'&&!e.shiftKey&&!['INPUT','TEXTAREA'].includes(document.activeElement.type==='text'?'INPUT':'')){e.preventDefault();undo()}else if(k==='KeyY'||(k==='KeyZ'&&e.shiftKey)){e.preventDefault();redo()}});
$('src').addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); $('upFile').click(); } });
$('src').addEventListener('click',async e=>{try {const source=sourceView();if(!source){$('upFile').click();return}if(!colorTarget){status('Пипетка: сначала выбери цвет в рецепте');return}const r=$('src').getBoundingClientRect();const fx=((e.clientX-r.left)/r.width*2)%1,fy=((e.clientY-r.top)/r.height*2)%1;
  const im=await loadImg(source.url);const cv=document.createElement('canvas');cv.width=im.width;cv.height=im.height;const x=cv.getContext('2d');x.drawImage(im,0,0);
  const px=Math.floor(fx*im.width),py=Math.floor(fy*im.height);const d=x.getImageData(Math.max(0,px-2),Math.max(0,py-2),5,5).data;let r_=0,g=0,b=0;for(let i=0;i<d.length;i+=4){r_+=d[i];g+=d[i+1];b+=d[i+2]}const n=d.length/4;
  const hex='#'+[r_,g,b].map(v=>Math.round(v/n).toString(16).padStart(2,'0')).join('');colorTarget.set(hex);buildPanel();status('Пипетка: '+hex)} catch(e) { status('Пипетка: '+e.message); }});
// ---- drawing over any layout: vector strokes in tile units, multiplied by a wallpaper group on the server ----
// A stroke is a list of control points [x, y]; [x, y, 1] is a corner. The curve between them is centripetal
// Catmull-Rom, the same as forge/layouts._catmull, so the overlay lies exactly on what the server draws.
let drawing=(localStorage.getItem('tileforge.draw') ?? (matchMedia('(pointer: coarse)').matches ? '0' : '1'))!=='0',cur=null,curPx=null,kGrid=null,hover=null,drag=null,overOn=false,base=null;
let curShape=null,holdT=0,holdPx=null,curFromNode=false,lastShape=null;
const isK=()=>!!recipe&&recipe.layout.type==='kaleido';
const DR=()=>recipe.draw||(recipe.draw={});
function sdef(sec,key){const s=schema&&schema.sections[sec];const p=s&&s.params.find(q=>q.key===key);return p?p.default:undefined}
function sparam(sec,key){const s=schema&&schema.sections[sec];return s&&s.params.find(q=>q.key===key)}
function crc(p0,p1,p2,p3,k,seg,out){
  const d01=Math.max(Math.hypot(p1[0]-p0[0],p1[1]-p0[1])**0.5,1e-6),d12=Math.max(Math.hypot(p2[0]-p1[0],p2[1]-p1[1])**0.5,1e-6),d23=Math.max(Math.hypot(p3[0]-p2[0],p3[1]-p2[1])**0.5,1e-6);
  const t1=d01,t2=t1+d12,t3=t2+d23;
  for(let j=0;j<k;j++){const t=t1+(t2-t1)*j/k,r=[0,0,seg];
    for(let d=0;d<2;d++){const A1=((t1-t)*p0[d]+t*p1[d])/t1,A2=((t2-t)*p1[d]+(t-t1)*p2[d])/d12,A3=((t3-t)*p2[d]+(t-t2)*p3[d])/d23;
      const B1=((t2-t)*A1+t*A2)/t2,B2=((t3-t)*A2+(t-t1)*A3)/(t3-t1);r[d]=((t2-t)*B1+(t-t1)*B2)/d12}
    out.push(r)}}
function catmull(pts){const xy=pts.map(p=>[p[0],p[1]]),n=xy.length;if(n<2)return xy.map(p=>[p[0],p[1],0]);
  const corner=pts.map(p=>p.length>2&&!!p[2]);
  const closed=n>3&&Math.hypot(xy[0][0]-xy[n-1][0],xy[0][1]-xy[n-1][1])<1e-6&&!corner[0];
  const cuts=[0];for(let i=1;i<n-1;i++)if(corner[i])cuts.push(i);cuts.push(n-1);
  const out=[];
  for(let c=0;c<cuts.length-1;c++){const s=cuts[c],Q=xy.slice(s,cuts[c+1]+1),m=Q.length;
    const prev=closed&&c===0?xy[n-2]:[2*Q[0][0]-Q[1][0],2*Q[0][1]-Q[1][1]];
    const next=closed&&c===cuts.length-2?xy[1]:[2*Q[m-1][0]-Q[m-2][0],2*Q[m-1][1]-Q[m-2][1]];
    const P=[prev,...Q,next];
    for(let i=1;i<P.length-2;i++){const k=Math.min(64,Math.max(6,Math.ceil(Math.hypot(P[i+1][0]-P[i][0],P[i+1][1]-P[i][1])*300)));crc(P[i-1],P[i],P[i+1],P[i+2],k,s+i-1,out)}}
  out.push([xy[n-1][0],xy[n-1][1],n-2]);return out}

// a hand-drawn polyline -> control points. Corners (a sharp turn) stay; between them "сглаживать" evens out the
// wobble of the hand and straightens nearly straight runs; then only the points that matter are kept.
function resample(P,step){const o=[P[0].slice()];let prev=P[0],rem=step;
  for(let i=1;i<P.length;i++){let a=prev,b=P[i],d=Math.hypot(b[0]-a[0],b[1]-a[1]);
    while(d>=rem&&d>1e-12){const t=rem/d;a=[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t];o.push(a);d=Math.hypot(b[0]-a[0],b[1]-a[1]);rem=step}
    rem-=d;prev=b}
  const L=P[P.length-1],q=o[o.length-1];if(Math.hypot(L[0]-q[0],L[1]-q[1])>step*0.35)o.push(L.slice());else o[o.length-1]=L.slice();return o}
function turnAt(R,i,k,closed){const n=R.length;let a,b;
  if(closed){const m=n-1;a=R[((i-k)%m+m)%m];b=R[(i+k)%m]}else{if(i-k<0||i+k>=n)return 0;a=R[i-k];b=R[i+k]}
  const c=R[i],v1=[c[0]-a[0],c[1]-a[1]],v2=[b[0]-c[0],b[1]-c[1]];
  return Math.abs(Math.atan2(v1[0]*v2[1]-v1[1]*v2[0],v1[0]*v2[0]+v1[1]*v2[1]))}
function findCorners(R,k,thr,closed){const n=closed?R.length-1:R.length,ang=[];for(let i=0;i<n;i++)ang.push(turnAt(R,i,k,closed));
  const out=[];for(let i=0;i<n;i++){if(ang[i]<thr)continue;let top=true;
    for(let j=-k;j<=k&&top;j++){if(!j)continue;const q=closed?((i+j)%n+n)%n:i+j;if(q<0||q>=n)continue;if(ang[q]>ang[i]||(ang[q]===ang[i]&&j<0))top=false}
    if(top)out.push(i)}
  return out}
function smoothOpen(R,sig){const n=R.length;if(n<3||sig<=0)return R.map(p=>p.slice());const r=Math.ceil(sig*2.5),w=[];for(let j=-r;j<=r;j++)w.push(Math.exp(-j*j/(2*sig*sig)));
  const at=i=>{if(i<0){const q=Math.min(-i,n-1);return[2*R[0][0]-R[q][0],2*R[0][1]-R[q][1]]}if(i>=n){const q=Math.max(2*n-2-i,0);return[2*R[n-1][0]-R[q][0],2*R[n-1][1]-R[q][1]]}return R[i]};
  const o=[];for(let i=0;i<n;i++){let x=0,y=0,s=0;for(let j=-r;j<=r;j++){const p=at(i+j);x+=w[j+r]*p[0];y+=w[j+r]*p[1];s+=w[j+r]}o.push([x/s,y/s])}
  o[0]=R[0].slice();o[n-1]=R[n-1].slice();return o}
function smoothClosed(R,sig){const m=R.length-1;if(m<4)return R.map(p=>p.slice());const r=Math.min(Math.ceil(sig*2.5),Math.floor(m/2)),w=[];for(let j=-r;j<=r;j++)w.push(Math.exp(-j*j/(2*sig*sig)));
  const o=[];for(let i=0;i<m;i++){let x=0,y=0,s=0;for(let j=-r;j<=r;j++){const p=R[((i+j)%m+m)%m];x+=w[j+r]*p[0];y+=w[j+r]*p[1];s+=w[j+r]}o.push([x/s,y/s])}
  o.push(o[0].slice());return o}
function rdp(P,eps){const n=P.length;if(n<3)return P.map(p=>p.slice());const keep=new Uint8Array(n);keep[0]=keep[n-1]=1;const st=[[0,n-1]];
  while(st.length){const[a,b]=st.pop();if(b-a<2)continue;const A=P[a],B=P[b],dx=B[0]-A[0],dy=B[1]-A[1],L=Math.hypot(dx,dy);let md=-1,mi=-1;
    for(let i=a+1;i<b;i++){const d=L<1e-12?Math.hypot(P[i][0]-A[0],P[i][1]-A[1]):Math.abs(dx*(A[1]-P[i][1])-dy*(A[0]-P[i][0]))/L;if(d>md){md=d;mi=i}}
    if(md>eps){keep[mi]=1;st.push([a,mi],[mi,b])}}
  return P.filter((_,i)=>keep[i]).map(p=>p.slice())}
function chordDev(P){const A=P[0],B=P[P.length-1],dx=B[0]-A[0],dy=B[1]-A[1],L=Math.hypot(dx,dy);if(L<1e-12)return Infinity;let md=0;
  for(const p of P)md=Math.max(md,Math.abs(dx*(A[1]-p[1])-dy*(A[0]-p[0]))/L);return md/L}
function vectorize(raw,pxu,relax,closed){
  const step=2.5/pxu;let R=resample(raw,step);if(R.length<2)return null;
  if(closed){R[R.length-1]=R[0].slice()}
  const k=6,cs=findCorners(R,k,relax?1.0:1.15,closed);
  let pieces=[],flags='';
  if(closed&&cs.length){const m=R.length-1,c0=cs[0];R=R.slice(c0,m).concat(R.slice(0,c0+1));const cc=cs.map(c=>(c-c0+m)%m).concat([m]);
    for(let i=0;i<cc.length-1;i++)pieces.push(R.slice(cc[i],cc[i+1]+1));flags='edge'}
  else if(closed){pieces=[R];flags='loop'}
  else{const cc=[0,...cs.filter(c=>c>=k&&c<=R.length-1-k),R.length-1];for(let i=0;i<cc.length-1;i++)if(cc[i+1]>cc[i])pieces.push(R.slice(cc[i],cc[i+1]+1))}
  const sig=relax?9/2.5:0,eps=(relax?1.4:0.6)/pxu,out=[];
  pieces.forEach((Q,pi)=>{
    let S=flags==='loop'?smoothClosed(Q,sig):smoothOpen(Q,sig);
    const len=S.reduce((a,p,i)=>i?a+Math.hypot(p[0]-S[i-1][0],p[1]-S[i-1][1]):0,0);
    if(relax&&flags!=='loop'&&chordDev(S)*len*pxu<Math.max(2.5,0.015*len*pxu))S=[S[0],S[S.length-1]];   // almost straight -> straight
    let D=rdp(S,eps);
    if(flags==='loop'&&D.length<5){D=resample(S,len/8)}
    D=D.map(p=>[+p[0].toFixed(4),+p[1].toFixed(4)]);
    if(out.length){out[out.length-1]=[out[out.length-1][0],out[out.length-1][1],1];D=D.slice(1)}else if(flags==='edge')D[0]=[D[0][0],D[0][1],1];
    out.push(...D)});
  if(flags==='edge'){const f=out[0];out[out.length-1]=[f[0],f[1],1]}
  if(flags==='loop'){out[out.length-1]=[out[0][0],out[0][1]]}
  return out.length>=2?out:null}

// ---- figures: a stroke that is nearly a line, an arc, a circle, an ellipse or a polygon becomes that exact figure.
// It is still plain nodes, so it stays editable. "фигуры" does it on release; holding the pointer still at the end of
// a stroke shows the figure before letting go (also with the box off). Work in screen pixels, answer in tile units.
const STEP15=Math.PI/12;
function snapAng(a,tol=5*Math.PI/180){const s=Math.round(a/STEP15)*STEP15;return Math.abs(a-s)<tol?s:a}
function plen(P){let l=0;for(let i=1;i<P.length;i++)l+=Math.hypot(P[i][0]-P[i-1][0],P[i][1]-P[i-1][1]);return l}
function fitLine(P){let cx=0,cy=0;for(const p of P){cx+=p[0];cy+=p[1]}cx/=P.length;cy/=P.length;let sxx=0,syy=0,sxy=0;
  for(const p of P){const x=p[0]-cx,y=p[1]-cy;sxx+=x*x;syy+=y*y;sxy+=x*y}
  const th=0.5*Math.atan2(2*sxy,sxx-syy),d=[Math.cos(th),Math.sin(th)];let dev=0;
  for(const p of P)dev=Math.max(dev,Math.abs((p[0]-cx)*d[1]-(p[1]-cy)*d[0]));return{c:[cx,cy],d,th,dev}}
function crossLines(a,b){const det=a.d[0]*b.d[1]-a.d[1]*b.d[0];if(Math.abs(det)<0.08)return null;
  const t=((b.c[0]-a.c[0])*b.d[1]-(b.c[1]-a.c[1])*b.d[0])/det;return[a.c[0]+t*a.d[0],a.c[1]+t*a.d[1]]}
function fitCircle(P){const n=P.length;let mx=0,my=0;for(const p of P){mx+=p[0];my+=p[1]}mx/=n;my/=n;
  let suu=0,svv=0,suv=0,suuu=0,svvv=0,suvv=0,svuu=0;
  for(const p of P){const u=p[0]-mx,v=p[1]-my;suu+=u*u;svv+=v*v;suv+=u*v;suuu+=u*u*u;svvv+=v*v*v;suvv+=u*v*v;svuu+=v*u*u}
  const det=suu*svv-suv*suv;if(Math.abs(det)<1e-9)return null;const bu=0.5*(suuu+suvv),bv=0.5*(svvv+svuu);
  const uc=(bu*svv-bv*suv)/det,vc=(suu*bv-suv*bu)/det,r=Math.sqrt(uc*uc+vc*vc+(suu+svv)/n),c=[mx+uc,my+vc];
  let e2=0,em=0;for(const p of P){const e=Math.hypot(p[0]-c[0],p[1]-c[1])-r;e2+=e*e;em=Math.max(em,Math.abs(e))}
  return{c,r,rms:Math.sqrt(e2/n),max:em}}
function signedArea(V){let a=0;for(let i=0;i<V.length;i++){const p=V[i],q=V[(i+1)%V.length];a+=p[0]*q[1]-q[0]*p[1]}return a/2}
function lineOf(P,fixed){const A=P[0],B=P[P.length-1],L=plen(P),ch=Math.hypot(B[0]-A[0],B[1]-A[1]);if(ch<0.8*L)return null;
  let dev=0;for(const p of P)dev=Math.max(dev,Math.abs((B[0]-A[0])*(A[1]-p[1])-(B[1]-A[1])*(A[0]-p[0]))/ch);
  if(dev>Math.max(3,0.035*L))return null;
  if(fixed.start&&fixed.end)return{name:'прямая',pts:[A,B]};
  const th=snapAng(Math.atan2(B[1]-A[1],B[0]-A[0])),d=[Math.cos(th)*ch,Math.sin(th)*ch];
  if(fixed.end)return{name:'прямая',pts:[[B[0]-d[0],B[1]-d[1]],B]};
  if(fixed.start)return{name:'прямая',pts:[A,[A[0]+d[0],A[1]+d[1]]]};
  const m=[(A[0]+B[0])/2,(A[1]+B[1])/2];return{name:'прямая',pts:[[m[0]-d[0]/2,m[1]-d[1]/2],[m[0]+d[0]/2,m[1]+d[1]/2]]}}
function arcOf(P,fixed){const f=fitCircle(P);if(!f||f.rms>0.035*f.r||f.max>0.09*f.r)return null;
  const L=plen(P);if(f.r>1.6*L)return null;                                    // so flat that it is a line
  let a0=Math.atan2(P[0][1]-f.c[1],P[0][0]-f.c[0]),sw=0,prev=a0;
  for(const p of P){const a=Math.atan2(p[1]-f.c[1],p[0]-f.c[0]);let d=a-prev;d-=2*Math.PI*Math.round(d/(2*Math.PI));sw+=d;prev=a}
  if(Math.abs(sw)<0.7||Math.abs(sw)>6||f.r*(1-Math.cos(Math.min(Math.abs(sw),Math.PI)/2))<6)return null;                              // 40 deg .. almost a full turn
  const n=Math.max(2,Math.ceil(Math.abs(sw)/(Math.PI/4))),pts=[];
  for(let i=0;i<=n;i++){const a=a0+sw*i/n;pts.push([f.c[0]+f.r*Math.cos(a),f.c[1]+f.r*Math.sin(a)])}
  if(fixed.start)pts[0]=P[0].slice();if(fixed.end)pts[n]=P[P.length-1].slice();
  return{name:'дуга',pts}}
function ellipseOf(P,loose){const Q=P.slice(0,-1),n=Q.length;let cx=0,cy=0;for(const p of Q){cx+=p[0];cy+=p[1]}cx/=n;cy/=n;
  let sxx=0,syy=0,sxy=0;for(const p of Q){const x=p[0]-cx,y=p[1]-cy;sxx+=x*x;syy+=y*y;sxy+=x*y}
  let th=0.5*Math.atan2(2*sxy,sxx-syy);const c=Math.cos(th),s=Math.sin(th);
  const loc=p=>[(p[0]-cx)*c+(p[1]-cy)*s,-(p[0]-cx)*s+(p[1]-cy)*c];
  let a4=0,b4=0,ab=0,ra=0,rb=0;for(const p of Q){const[x,y]=loc(p),x2=x*x,y2=y*y;a4+=x2*x2;b4+=y2*y2;ab+=x2*y2;ra+=x2;rb+=y2}
  const det=a4*b4-ab*ab;if(det<=0)return null;const A=(ra*b4-rb*ab)/det,B=(a4*rb-ab*ra)/det;if(A<=0||B<=0)return null;
  let e2=0,em=0;for(const p of Q){const[x,y]=loc(p),r=Math.sqrt(x*x*A+y*y*B)-1;e2+=r*r;em=Math.max(em,Math.abs(r))}
  if(!loose&&(Math.sqrt(e2/n)>0.06||em>0.16))return null;
  let a=1/Math.sqrt(A),b=1/Math.sqrt(B);const circ=Math.min(a,b)/Math.max(a,b)>0.88;
  const[x0,y0]=loc(P[0]);let t0=Math.atan2(y0/b,x0/a);
  if(circ){a=b=(a+b)/2;t0+=th;th=0}else{const th2=snapAng(th);t0+=0;th=th2}
  const dir=signedArea(Q)>=0?1:-1,m=Math.min(a,b)/Math.max(a,b)>0.5?8:12,u=[Math.cos(th),Math.sin(th)],v=[-Math.sin(th),Math.cos(th)],pts=[];
  for(let k=0;k<m;k++){const t=t0+dir*2*Math.PI*k/m,x=a*Math.cos(t),y=b*Math.sin(t);pts.push([cx+x*u[0]+y*v[0],cy+x*u[1]+y*v[1]])}
  pts.push(pts[0].slice());return{name:circ?'окружность':'эллипс',pts,c:[cx,cy]}}
const NGON={3:'треугольник',4:'четырёхугольник',5:'пятиугольник',6:'шестиугольник',7:'семиугольник',8:'восьмиугольник'};
function polygonOf(P,k,closed,R=P){
  const m=closed?P.length-1:P.length;let cs=findCorners(P,k,0.62,closed);
  if(!closed)cs=cs.filter(c=>c>=k&&c<=P.length-1-k);
  const sideOf=(a,b)=>{const seg=[],cnt=closed?((b-a+m)%m||m):(b-a);for(let t=0;t<=cnt;t++)seg.push(P[(a+t)%m]);return seg};
  let sides;
  for(let pass=0;pass<12;pass++){                                              // fit sides; merge neighbours that run straight on
    const idx=closed?cs:[0,...cs,P.length-1],ns=closed?cs.length:idx.length-1;
    if((closed&&ns<3)||(!closed&&ns<2)||ns>10)return null;
    sides=[];for(let i=0;i<ns;i++){const seg=sideOf(idx[i],closed?idx[(i+1)%ns]:idx[i+1]);if(seg.length<4)return null;
      const tr=Math.floor(seg.length*0.15),ln=fitLine(seg.slice(tr,seg.length-tr)),A=seg[0],B=seg[seg.length-1];
      const dd=[B[0]-A[0],B[1]-A[1]];if(ln.d[0]*dd[0]+ln.d[1]*dd[1]<0){ln.d=[-ln.d[0],-ln.d[1]]}
      ln.len=Math.hypot(dd[0],dd[1]);sides.push(ln)}
    let merged=false;
    for(let i=closed?0:1;i<ns;i++){const p=sides[(i-1+ns)%ns],q=sides[i];if(Math.abs(p.d[0]*q.d[1]-p.d[1]*q.d[0])<0.26&&p.d[0]*q.d[0]+p.d[1]*q.d[1]>0){
      cs.splice(closed?i:i-1,1);merged=true;break}}
    if(!merged)break}
  if(closed&&sides.length>6)return null;                                       // up to a hexagon; more sides read as a circle
  for(const sd of sides)if(sd.dev>Math.max(2.5,0.05*sd.len))return null;        // the sides must be straight
  const ns=sides.length,V=[];
  if(closed){for(let i=0;i<ns;i++){const q=crossLines(sides[(i-1+ns)%ns],sides[i]);if(!q)return null;V.push(q)}}
  else{V.push(P[0].slice());for(let i=1;i<ns;i++){const q=crossLines(sides[i-1],sides[i]);if(!q)return null;V.push(q)}V.push(P[P.length-1].slice())}
  for(let i=closed?0:1;i<(closed?V.length:V.length-1);i++){const q=V[i],a=V[(i-1+V.length)%V.length],b=V[(i+1)%V.length];   // a real corner: the stroke passes by the vertex
    const ms=Math.min(Math.hypot(q[0]-a[0],q[1]-a[1]),Math.hypot(q[0]-b[0],q[1]-b[1]));let best=1e9;for(const p of R)best=Math.min(best,Math.hypot(p[0]-q[0],p[1]-q[1]));
    if(best>0.09*ms)return null}
  if(!closed)return{name:'ломаная',pts:V.map((q,i)=>i&&i<V.length-1?[q[0],q[1],1]:q)};
  const n=V.length,Ls=V.map((q,i)=>Math.hypot(V[(i+1)%n][0]-q[0],V[(i+1)%n][1]-q[1])),mL=Ls.reduce((a,b)=>a+b)/n;
  const ang=V.map((q,i)=>{const p=V[(i-1+n)%n],r=V[(i+1)%n],a1=Math.atan2(p[1]-q[1],p[0]-q[0]),a2=Math.atan2(r[1]-q[1],r[0]-q[0]);let d=Math.abs(a1-a2);if(d>Math.PI)d=2*Math.PI-d;return d});
  const tol=12*Math.PI/180,tolR=(n===3?7:10)*Math.PI/180,eqS=Ls.every(l=>Math.abs(l-mL)<(n===3?0.08:0.11)*mL),dir=signedArea(V)>=0?1:-1;
  let c=[0,0];for(const q of V){c[0]+=q[0]/n;c[1]+=q[1]/n}
  const close=W=>{const out=W.map(q=>[q[0],q[1],1]);out.push(out[0].slice());return out};
  if(n===4&&ang.every(a=>Math.abs(a-Math.PI/2)<tol)){                          // rectangle / square
    let sx=0,sy=0;for(const sd of sides){const a=4*Math.atan2(sd.d[1],sd.d[0]);sx+=Math.cos(a);sy+=Math.sin(a)}
    const th=snapAng(Math.atan2(sy,sx)/4),u=[Math.cos(th),Math.sin(th)],v=[-u[1],u[0]];
    let pu=V.map(q=>(q[0]-c[0])*u[0]+(q[1]-c[1])*u[1]),pv=V.map(q=>(q[0]-c[0])*v[0]+(q[1]-c[1])*v[1]);
    let w=(Math.max(...pu)-Math.min(...pu))/2,h=(Math.max(...pv)-Math.min(...pv))/2;const sq=Math.abs(w-h)<0.1*Math.max(w,h);if(sq)w=h=(w+h)/2;
    let R=[[-w,-h],[w,-h],[w,h],[-w,h]].map(([x,y])=>[c[0]+x*u[0]+y*v[0],c[1]+x*u[1]+y*v[1]]);
    if((signedArea(R)>=0?1:-1)!==dir)R.reverse();
    let i0=0,bd=1e9;R.forEach((q,i)=>{const d=Math.hypot(q[0]-V[0][0],q[1]-V[0][1]);if(d<bd){bd=d;i0=i}});R=R.slice(i0).concat(R.slice(0,i0));
    return{name:sq?'квадрат':'прямоугольник',pts:close(R),c}}
  const reg=eqS&&ang.every(a=>Math.abs(a-Math.PI*(n-2)/n)<tolR);
  if(reg&&n<=8){let Rr=0;for(const q of V)Rr+=Math.hypot(q[0]-c[0],q[1]-c[1])/n;                 // regular polygon
    const f0=snapAng(Math.atan2(V[0][1]-c[1],V[0][0]-c[0])),R=[];
    for(let i=0;i<n;i++){const a=f0+dir*2*Math.PI*i/n;R.push([c[0]+Rr*Math.cos(a),c[1]+Rr*Math.sin(a)])}
    return{name:n===3?'равносторонний треугольник':'правильный '+NGON[n],pts:close(R),c}}
  if(n===4&&eqS)return{name:'ромб',pts:close(V),c};
  return{name:NGON[n]||'многоугольник',pts:close(V),c}}
function resid(P,pts){const C=catmull(pts);let s=0;                           // mean distance from the stroke to a figure
  for(const p of P){let b=1e9;for(let i=1;i<C.length;i++){const a=C[i-1],q=C[i],dx=q[0]-a[0],dy=q[1]-a[1],l2=dx*dx+dy*dy;
    const t=l2?Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/l2)):0;b=Math.min(b,Math.hypot(a[0]+t*dx-p[0],a[1]+t*dy-p[1]))}s+=b}
  return s/P.length}
function shapeOf(raw,pxu,fixed){
  let P=resample(raw.map(p=>[p[0]*pxu,p[1]*pxu]),2.5);if(P.length<8)return null;
  const L=plen(P);if(L<24)return null;
  const gap=Math.hypot(P[0][0]-P[P.length-1][0],P[0][1]-P[P.length-1][1]);
  const closed=!fixed.end&&L>50&&gap<Math.max(14,0.15*L);
  const k=Math.max(3,Math.min(12,Math.round(0.05*L/2.5)));
  let out=null;
  if(closed){let cut=P.length-1,bd=gap;                                           // trim an overshoot past the start, close
    for(let i=Math.floor(P.length*0.7);i<P.length;i++){const d=Math.hypot(P[i][0]-P[0][0],P[i][1]-P[0][1]);if(d<bd){bd=d;cut=i}}
    P=P.slice(0,cut+1);P.push(P[0].slice());P=resample(P,2.5);P[P.length-1]=P[0].slice();
    const S=smoothClosed(P,1.6),pg=polygonOf(S,k,true,P),el=ellipseOf(S);
    if(pg){const e=el||ellipseOf(S,true);out=e&&resid(P,pg.pts)>0.85*resid(P,e.pts)?el:pg}else out=el;   // a polygon has to beat the round fit
    if(out&&fixed.start){let bi=0,bd2=1e18;out.pts.forEach((q,i)=>{const d=(q[0]-P[0][0])**2+(q[1]-P[0][1])**2;if(d<bd2){bd2=d;bi=i}});   // through the node it starts from
      const dx=P[0][0]-out.pts[bi][0],dy=P[0][1]-out.pts[bi][1];out.pts=out.pts.map(q=>q.length>2?[q[0]+dx,q[1]+dy,1]:[q[0]+dx,q[1]+dy])}}
  else{const S=smoothOpen(P,1.6);out=lineOf(S,fixed);
    if(!out){const pg=polygonOf(S,k,false,P),ar=arcOf(S,fixed);out=pg&&ar?(resid(P,pg.pts)<0.6*resid(P,ar.pts)?pg:ar):pg||ar}}
  if(!out)return null;
  if(out.c&&kGrid&&!fixed.start){const sx=pxu/(2*kGrid[0]),sy=pxu/(2*kGrid[1]);              // centre onto a cell centre or corner
    const t=[Math.round(out.c[0]/sx)*sx,Math.round(out.c[1]/sy)*sy],dx=t[0]-out.c[0],dy=t[1]-out.c[1];
    if(Math.hypot(dx,dy)<10)out.pts=out.pts.map(q=>q.length>2?[q[0]+dx,q[1]+dy,1]:[q[0]+dx,q[1]+dy])}
  return{name:out.name,pts:out.pts.map(q=>{const r=[+(q[0]/pxu).toFixed(4),+(q[1]/pxu).toFixed(4)];if(q.length>2)r.push(1);return r})}}
function setDraw(on){drawing=on;localStorage.setItem('tileforge.draw',on?'1':'0');drawSync();redrawOverlay()}
function drawSync(){if(!recipe||!schema)return;const k=isK(),d=recipe.draw||{};
  $('dGroup').value=k?(recipe.layout.group||'p4m'):(d.group||'p1');
  $('dCells').value=k?(recipe.layout.cells??2):(d.cells??1);
  $('dStyleW').style.display=k?'none':'';$('dStyle').value=d.style||'joint';
  const st=k?'joint':(d.style||'joint'),w=$('dWidth');
  if(st==='joint'){const jp=sparam('shape','joint_px')||{min:1,max:40,step:0.5,default:8};$('dWidthL').textContent='шов';w.title='Ширина шва — та же, что в разделе формы';
    w.min=jp.min;w.max=jp.max;w.step=jp.step;w.value=(recipe.shape||{}).joint_px??jp.default}
  else{$('dWidthL').textContent='толщина';w.title='Толщина линии рисунка';w.min=1;w.max=48;w.step=0.5;w.value=d.width??8}
  const jc=(recipe.colors||{}).joint_color||sdef('colors','joint_color')||'#3a3530';
  $('dColor').value=d.color||jc;$('dColor').classList.toggle('unset',!d.color&&st==='ridge');$('dColorReset').disabled=!d.color;
  $('dColor').title=d.color?'Цвет линии':st==='ridge'?'Валик без цвета — выбери, чтобы покрасить':'Цвет шва (из раздела цветов) — выбери свой для линий';
  $('drawBtn').classList.toggle('active',drawing);$('drawBtn').setAttribute('aria-pressed',String(drawing));$('draw').classList.toggle('on',drawing);
  const n=(recipe.strokes||[]).length;$('strokeN').textContent=n?`штрихов: ${n}`:'';$('strokeUndo').disabled=$('strokeClear').disabled=!n;
  $('dFree').style.visibility=lastShape&&(recipe.strokes||[])[lastShape.idx]&&JSON.stringify(recipe.strokes[lastShape.idx])===lastShape.pts?'visible':'hidden'}
function canvasSize(){const c=$('draw'),r=c.getBoundingClientRect();if(c.width!==Math.round(r.width)||c.height!==Math.round(r.height)){c.width=Math.round(r.width);c.height=Math.round(r.height)}return [c.width,c.height]}
const reps=()=>Number($('rep').value);
function offs(){const n=reps(),o=[];for(let i=-1;i<=n;i++)for(let j=-1;j<=n;j++)o.push([i,j]);return o}
function toScr(p,o){const c=$('draw'),n=reps();return[(p[0]+o[0])/n*c.width,(p[1]+o[1])/n*c.height]}
function mpos(e){const r=$('draw').getBoundingClientRect();return[e.clientX-r.left,e.clientY-r.top]}
function evPt(e){const r=$('draw').getBoundingClientRect();const n=reps();return [(e.clientX-r.left)/r.width*n,(e.clientY-r.top)/r.height*n]}
function hitNode(m,rad=8){let best=null,bd=rad;(recipe.strokes||[]).forEach((s,si)=>s.forEach((p,k)=>{for(const o of offs()){const q=toScr(p,o),d=Math.hypot(q[0]-m[0],q[1]-m[1]);if(d<bd){bd=d;best={s:si,k,o}}}}));return best}
function hitCurve(m,rad=6){let best=null,bd=rad;const c=$('draw'),n=reps();
  (recipe.strokes||[]).forEach((s,si)=>{const C=catmull(s);for(const o of offs())for(let i=1;i<C.length;i++){
    const a=toScr(C[i-1],o),b=toScr(C[i],o),dx=b[0]-a[0],dy=b[1]-a[1],L2=dx*dx+dy*dy;const t=L2?Math.max(0,Math.min(1,((m[0]-a[0])*dx+(m[1]-a[1])*dy)/L2)):0;
    const d=Math.hypot(a[0]+t*dx-m[0],a[1]+t*dy-m[1]);if(d<bd){bd=d;best={s:si,seg:C[i-1][2],p:[(a[0]+t*dx)/c.width*n-o[0],(a[1]+t*dy)/c.height*n-o[1]]}}}});
  return best}
// nodes that sit on the same spot of the tile (also through the wrap) move together: joined strokes stay joined
function linked(hn){const P=recipe.strokes[hn.s][hn.k],out=[];(recipe.strokes||[]).forEach((s,si)=>s.forEach((p,k)=>{const dx=p[0]-P[0],dy=p[1]-P[1];
  if(Math.abs(dx-Math.round(dx))<1e-6&&Math.abs(dy-Math.round(dy))<1e-6)out.push({s:si,k,x:p[0],y:p[1]})}));return out}
function redrawOverlay(){const c=$('draw');if(!recipe)return;const[w,h]=canvasSize();const x=c.getContext('2d');x.clearRect(0,0,w,h);drawSync();
  if(!drawing||!(overOn||cur||drag))return;                // shown while the pointer is over the tile; the render speaks otherwise
  const n=reps();
  if(kGrid){x.save();x.setLineDash([3,4]);x.lineWidth=1;const[gN,gM]=kGrid;         // symmetry cells: a stroke repeats in every one
    for(let i=0;i<=n*gN;i++){x.strokeStyle=i%gN?'rgba(70,150,230,0.35)':'rgba(70,150,230,0.8)';x.beginPath();x.moveTo(i/(n*gN)*w,0);x.lineTo(i/(n*gN)*w,h);x.stroke()}
    for(let j=0;j<=n*gM;j++){x.strokeStyle=j%gM?'rgba(70,150,230,0.35)':'rgba(70,150,230,0.8)';x.beginPath();x.moveTo(0,j/(n*gM)*h);x.lineTo(w,j/(n*gM)*h);x.stroke()}x.restore()}
  const O=offs();
  const path=(pts,col,wd)=>{x.strokeStyle=col;x.lineWidth=wd;x.lineJoin='round';x.lineCap='round';
    for(const o of O){x.beginPath();pts.forEach((p,k)=>{const q=toScr(p,o);k?x.lineTo(q[0],q[1]):x.moveTo(q[0],q[1])});x.stroke()}};
  const st=recipe.strokes||[];
  for(const s of st){const C=catmull(s);path(C,'rgba(20,16,10,0.55)',4);path(C,'rgba(255,214,110,0.95)',2)}
  if(cur&&cur.length>1){if(curShape){const C=catmull(curShape.pts);path(cur,'rgba(255,240,180,0.35)',1.5);path(C,'rgba(10,30,40,0.7)',5);path(C,'rgba(120,230,255,1)',2.5)}
    else{path(cur,'rgba(20,16,10,0.6)',5);path(cur,'rgba(255,240,180,1)',2.5)}}
  st.forEach((s,si)=>s.forEach((p,k)=>{for(const o of O){const q=toScr(p,o);if(q[0]<-8||q[1]<-8||q[0]>w+8||q[1]>h+8)continue;
    const hot=hover&&hover.s===si&&hover.k===k,r=hot?5.5:3.2;x.fillStyle=hot?'#fff3c4':'rgba(255,214,110,0.95)';x.strokeStyle='rgba(20,16,10,0.85)';x.lineWidth=1.2;
    x.beginPath();if(p[2])x.rect(q[0]-r,q[1]-r,2*r,2*r);else x.arc(q[0],q[1],r,0,7);x.fill();x.stroke()}}))}
const cvs=$('draw');
cvs.addEventListener('pointerenter',()=>{overOn=true;redrawOverlay()});
cvs.addEventListener('pointerleave',()=>{overOn=false;hover=null;if(!cur&&!drag)redrawOverlay()});
cvs.addEventListener('pointerdown',e=>{if(!drawing||e.button!==0)return;e.preventDefault();try{cvs.setPointerCapture(e.pointerId)}catch(_){}
  const m=mpos(e),hn=hitNode(m);
  if(hn&&e.altKey){const p=recipe.strokes[hn.s][hn.k];if(p.length>2)p.length=2;else p.push(1);changed();redrawOverlay();return}   // corner <-> smooth
  if(hn&&!e.shiftKey){drag={hn,lk:linked(hn),moved:false,p0:evPt(e)};return}
  const p=evPt(e);base=[Math.floor(p[0]),Math.floor(p[1])];let q=[p[0]-base[0],p[1]-base[1]];
  if(hn){const s=recipe.strokes[hn.s][hn.k];q=[s[0]+hn.o[0]-base[0],s[1]+hn.o[1]-base[1]]}       // Shift: a new stroke out of that node
  cur=[q];curPx=[m];curShape=null;curFromNode=!!hn;clearTimeout(holdT)});
function holdShape(){if(!cur||cur.length<4)return;const sh=shapeOf(cur,$('draw').width/reps(),{start:curFromNode,end:false});
  if(sh){curShape=sh;holdPx=curPx[curPx.length-1];status('Фигура: '+sh.name+' — отпусти, чтобы поставить; поведёшь дальше — снова от руки');redrawOverlay()}}
cvs.addEventListener('pointermove',e=>{if(!drawing)return;const m=mpos(e);
  if(drag){const p=evPt(e),dx=p[0]-drag.p0[0],dy=p[1]-drag.p0[1];                        // the node keeps the grab offset
    for(const l of drag.lk){const t=recipe.strokes[l.s][l.k];t[0]=+(l.x+dx).toFixed(4);t[1]=+(l.y+dy).toFixed(4)}drag.moved=true;redrawOverlay();changed();return}
  if(cur){const L=curPx[curPx.length-1];if(Math.hypot(m[0]-L[0],m[1]-L[1])<2)return;
    if(curShape&&holdPx&&Math.hypot(m[0]-holdPx[0],m[1]-holdPx[1])>8){curShape=null;status('Рисую от руки')}
    curPx.push(m);const p=evPt(e);cur.push([p[0]-base[0],p[1]-base[1]]);clearTimeout(holdT);holdT=setTimeout(holdShape,450);redrawOverlay();return}
  const hv=hitNode(m);if((hv&&(!hover||hv.s!==hover.s||hv.k!==hover.k))||(!hv&&hover)){hover=hv;redrawOverlay()}
  cvs.style.cursor=hv?(e.altKey?'pointer':'move'):'crosshair'});
cvs.addEventListener('pointerup',e=>{if(!drawing)return;
  if(drag){drag=null;redrawOverlay();return}
  if(!cur)return;{const m=mpos(e),L=curPx[curPx.length-1];if(Math.hypot(m[0]-L[0],m[1]-L[1])>0.5){curPx.push(m);const p=evPt(e);cur.push([p[0]-base[0],p[1]-base[1]])}}
  const raw=cur,pxs=curPx;cur=null;curPx=null;
  let len=0;for(let i=1;i<pxs.length;i++)len+=Math.hypot(pxs[i][0]-pxs[i-1][0],pxs[i][1]-pxs[i-1][1]);
  if(len<6){redrawOverlay();return}
  const pxu=$('draw').width/reps(),end=raw[raw.length-1];
  let closed=len>40&&Math.hypot(pxs[0][0]-pxs[pxs.length-1][0],pxs[0][1]-pxs[pxs.length-1][1])<10;
  let endSnap=false;
  if(!closed){const hn=hitNode(pxs[pxs.length-1],9);if(hn){endSnap=true;const s=recipe.strokes[hn.s][hn.k];raw[raw.length-1]=[s[0]+hn.o[0]-base[0],s[1]+hn.o[1]-base[1]]}}   // the end snaps onto a node
  else raw[raw.length-1]=raw[0].slice();
  clearTimeout(holdT);const free=vectorize(raw,pxu,$('dRelax').checked,closed);
  const sh=curShape||($('dShapes').checked?shapeOf(raw,pxu,{start:curFromNode,end:endSnap}):null);curShape=null;
  const v=sh?sh.pts:free;
  if(v){recipe.strokes=(recipe.strokes||[]).concat([v]);lastShape=sh&&free?{idx:recipe.strokes.length-1,pts:JSON.stringify(sh.pts),free}:null;
    if(sh)status('Фигура: '+sh.name+' · «от руки» вернёт штрих как нарисован');changed()}redrawOverlay()});
cvs.addEventListener('dblclick',e=>{if(!drawing)return;const m=mpos(e),hn=hitNode(m);
  if(hn){const s=recipe.strokes[hn.s],L=s.length,loop=L>3&&Math.hypot(s[0][0]-s[L-1][0],s[0][1]-s[L-1][1])<1e-6;
    if(L<=2||(loop&&L<=4))recipe.strokes.splice(hn.s,1);
    else if(loop&&(hn.k===0||hn.k===L-1)){s.pop();s.shift();s.push([s[0][0],s[0][1]])}           // a closed outline stays closed
    else s.splice(hn.k,1);hover=null;changed();redrawOverlay();return}
  const hc=hitCurve(m);if(hc){recipe.strokes[hc.s].splice(hc.seg+1,0,[+hc.p[0].toFixed(4),+hc.p[1].toFixed(4)]);changed();redrawOverlay()}});
document.addEventListener('keydown',e=>{if(e.key==='Alt'&&hover)cvs.style.cursor='pointer'});
$('drawBtn').onclick=()=>setDraw(!drawing);
$('strokeUndo').onclick=()=>{if((recipe.strokes||[]).length){recipe.strokes=recipe.strokes.slice(0,-1);changed();redrawOverlay()}};
$('strokeClear').onclick=()=>{recipe.strokes=[];changed();redrawOverlay()};
$('dGroup').onchange=e=>{if(isK())recipe.layout.group=e.target.value;else DR().group=e.target.value;buildPanel();changed()};
$('dCells').onchange=e=>{const v=Math.max(1,Math.min(12,Math.round(Number(e.target.value)||1)));if(isK())recipe.layout.cells=v;else DR().cells=v;buildPanel();changed()};
$('dStyle').onchange=e=>{DR().style=e.target.value;drawSync();changed()};
$('dWidth').oninput=e=>{const v=Number(e.target.value);if((isK()?'joint':(DR().style||'joint'))==='joint')(recipe.shape=recipe.shape||{}).joint_px=v;else DR().width=v;changed()};
$('dWidth').onchange=()=>buildPanel();
$('dColor').oninput=e=>{DR().color=e.target.value;$('dColorReset').disabled=false;$('dColor').classList.remove('unset');changed()};
$('dColorReset').onclick=()=>{delete DR().color;drawSync();changed()};
$('dShapes').checked=localStorage.getItem('tileforge.shapes')!=='0';$('dShapes').onchange=e=>localStorage.setItem('tileforge.shapes',e.target.checked?'1':'0');
$('dFree').onclick=()=>{const st=recipe.strokes||[];if(!lastShape||JSON.stringify(st[lastShape.idx])!==lastShape.pts)return;
  st[lastShape.idx]=lastShape.free;lastShape=null;changed();redrawOverlay();status('Штрих — как нарисован')};
$('dRelax').checked=localStorage.getItem('tileforge.relax')!=='0';$('dRelax').onchange=e=>localStorage.setItem('tileforge.relax',e.target.checked?'1':'0');
window.addEventListener('resize',redrawOverlay);
function orcaSettings(){const o=(recipe&&recipe.orca)||{},d={tile_mm:20,depth_mm:0.6,object_mm:40,nozzle:0.4,filter:1};const g_=k=>Number(o[k]??sdef('orca',k)??d[k]);
  return{tile_mm:g_('tile_mm'),depth_mm:g_('depth_mm'),object_mm:g_('object_mm'),nozzle:g_('nozzle'),filter:g_('filter')}}
// ---- input picture: upload, drag-n-drop, paste; the server re-encodes it to PNG in <out>/inputs
function releaseMap(entry) {
  if (!entry) return;
  imgCache.delete(entry.url);
  URL.revokeObjectURL(entry.url);
}
function setPicture(p){
  releaseMap(incoming.color); incoming.color = null;
  if(p)recipe.picture=p;else delete recipe.picture;
  buildPanel();changed();
}
function uploadFile(file) {
  const task = storePicture(file);
  uploads.add(task);
  task.finally(() => uploads.delete(task));
}
async function storePicture(f){if(!ready||!f)return;if(f.type&&!f.type.startsWith('image/')){status('Это не картинка: '+f.name);return}
  status('Загружаю '+(f.name||'картинку')+'…');
  try{const r=await fetch(apiPath('/api/upload?name='+encodeURIComponent(f.name||'paste.png')),{method:'POST',headers:{'Content-Type':'application/octet-stream','X-TileForge':'1'},body:f});
    const j=await r.json();if(!r.ok||j.error)throw new Error(j.error||j.detail||('HTTP '+r.status));
    setPicture(j.picture);$('picInfo').textContent=`${j.size[0]}×${j.size[1]}`;status('Картинка: '+j.picture)}catch(e){status('Ошибка загрузки: '+e.message)}}
$('upBtn').onclick=()=>$('upFile').click();
$('upFile').onchange=e=>{uploadFile(e.target.files[0]);e.target.value=''};
$('picClear').onclick=()=>{setPicture(null);$('picInfo').textContent=''};
for(const t of [$('side')]){
  t.addEventListener('dragover',e=>{if([...e.dataTransfer.types].includes('Files')){e.preventDefault();$('src').classList.add('over')}});
  t.addEventListener('dragleave',e=>{if(!t.contains(e.relatedTarget))$('src').classList.remove('over')});
  t.addEventListener('drop',e=>{e.preventDefault();$('src').classList.remove('over');const f=[...e.dataTransfer.files].find(x=>x.type.startsWith('image/'))||e.dataTransfer.files[0];
    if(f)uploadFile(f);else status('Перетащи файл картинки (ссылку со страницы браузер не отдаёт)')})}
document.addEventListener('dragover',e=>e.preventDefault());document.addEventListener('drop',e=>e.preventDefault());
document.addEventListener('paste',e=>{if(['INPUT','TEXTAREA'].includes(document.activeElement.tagName))return;const f=[...(e.clipboardData||{}).files||[]].find(x=>x.type.startsWith('image/'));if(f){e.preventDefault();uploadFile(f)}});

let initStarted = false;
function startWhenVisible() {
  if (ready || initialFailed || initStarted || inflight || renderWhenVisible || !pageVisible()) return;
  initStarted = true;
  init().catch(error => previewError(error)).finally(() => { initStarted = false; });
}
$('startupRetry').onclick = () => {
  initialFailed = false;
  renderWhenVisible = false;
  $('startup').setAttribute('aria-busy', 'true');
  delete $('startup').dataset.state;
  $('startupStatus').textContent = 'Загружаю рецепт и готовлю предпросмотр плитки…';
  $('startupRetry').hidden = true;
  startWhenVisible();
};
const resume = () => { startWhenVisible(); resumeRender(); };
const startObserver = new ResizeObserver(resume);
startObserver.observe(document.documentElement);
document.addEventListener('visibilitychange', resume);
window.addEventListener('resize', resume);
new ResizeObserver(redrawOverlay).observe($('pwrap'));
startWhenVisible();


// ---- 3D preview: the material on a sphere, cube, cylinder or plane (WebGL2), the same light as the flat view.
// "Как печать" shows grey plastic with the OrcaSlicer tile and depth in millimetres on a model of the given size.
(function(){
'use strict';
const $=id=>document.getElementById(id);
const V={gl:null,prog:null,mesh:{},tex:{},rx:0.42,ry:0.55,dist:2.6,auto:true,drag:null,raf:0,shape:'sphere',t0:performance.now(),ready:false,pace:BBPace.pacer(),rest:0,drawn:null,took:0};
const VS=`#version 300 es
precision highp float;
in vec3 aP;in vec3 aN;in vec3 aT;in vec2 aU;in float aE;
uniform mat4 uMVP;uniform mat4 uM;uniform sampler2D tH;uniform float uDisp;uniform vec2 uRep;uniform float uLod;uniform float uBlur;
out vec3 vN;out vec3 vT;out vec2 vU;out vec3 vW;out float vE;
void main(){vec2 uv=aU*uRep;float h=textureLod(tH,uv,max(uLod,uBlur)).r;vec3 p=aP+aN*(h-0.5)*uDisp*aE;
 vec4 w=uM*vec4(p,1.);vW=w.xyz;vN=mat3(uM)*aN;vT=mat3(uM)*aT;vU=uv;vE=aE;gl_Position=uMVP*vec4(p,1.);}`;
const FS=`#version 300 es
precision highp float;
in vec3 vN;in vec3 vT;in vec2 vU;in vec3 vW;in float vE;
uniform sampler2D tC,tN,tA,tR,tH;uniform vec3 uL,uEye;uniform float uPlastic,uNrm,uBlur,uSlope,uTex,uFadeN;
out vec4 o;
void main(){vec3 N=normalize(vN);vec3 T=normalize(vT-N*dot(N,vT));vec3 B=cross(N,T);
 vec3 tn=texture(tN,vU,uBlur).xyz*2.-1.;tn.xy*=uNrm;
 if(uPlastic>0.5){float e=exp2(uBlur)/uTex,l=max(uBlur,0.);                 // slope of the printed surface: depth_mm / tile_mm per tile
  float hx=textureLod(tH,vU+vec2(e,0.),l).r-textureLod(tH,vU-vec2(e,0.),l).r,hy=textureLod(tH,vU+vec2(0.,e),l).r-textureLod(tH,vU-vec2(0.,e),l).r;
  tn=normalize(vec3(-hx/(2.*e)*uSlope,hy/(2.*e)*uSlope,1.));}
 if(uFadeN>0.5)tn=normalize(mix(vec3(0.,0.,1.),tn,vE));vec3 n=normalize(T*tn.x+B*tn.y+N*max(tn.z,0.05));
 vec3 alb=pow(texture(tC,vU).rgb,vec3(2.2));float r=clamp(texture(tR,vU).r,0.06,1.);float ao=texture(tA,vU,uBlur).r;
 if(uPlastic>0.5){alb=vec3(0.62,0.64,0.66);r=0.42;ao=mix(1.,ao,0.6);}
 vec3 V=normalize(uEye-vW);vec3 L=normalize(uL);vec3 H=normalize(L+V);
 float nl=max(dot(n,L),0.),nh=max(dot(n,H),0.),nv=max(dot(n,V),1e-3),hv=max(dot(H,V),0.);
 float a=r*r,a2=a*a,dd=nh*nh*(a2-1.)+1.,D=a2/(3.14159*dd*dd),k=(r+1.)*(r+1.)/8.;
 float G=nv/(nv*(1.-k)+k)*nl/(nl*(1.-k)+k),F=0.04+0.96*pow(1.-hv,5.);
 vec3 spec=vec3(D*G*F/(4.*nv*max(nl,1e-3)+1e-4));
 vec3 amb=alb*ao*(0.22+0.12*n.y)+vec3(0.02)*ao;
 vec3 c=amb+(alb/3.14159*(1.-F)*2.9+spec*2.2)*nl*mix(1.,ao,0.5);
 o=vec4(pow(c/(1.+c*0.12),vec3(1./2.2)),1.);}`;

function sh(gl,type,src){const s=gl.createShader(type);gl.shaderSource(s,src);gl.compileShader(s);if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s));return s}
function build(arr){const gl=V.gl,m={n:arr.idx.length};m.vao=gl.createVertexArray();gl.bindVertexArray(m.vao);
 const at=(name,data,size)=>{const loc=gl.getAttribLocation(V.prog,name);if(loc<0)return;const b=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,b);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(data),gl.STATIC_DRAW);gl.enableVertexAttribArray(loc);gl.vertexAttribPointer(loc,size,gl.FLOAT,false,0,0)};
 at('aP',arr.p,3);at('aN',arr.n,3);at('aT',arr.t,3);at('aU',arr.u,2);at('aE',arr.e,1);
 const ib=gl.createBuffer();gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,ib);gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,new Uint32Array(arr.idx),gl.STATIC_DRAW);gl.bindVertexArray(null);return m}
function grid(nu,nv,f){const a={p:[],n:[],t:[],u:[],e:[],idx:[]};const base=0;
 for(let j=0;j<=nv;j++)for(let i=0;i<=nu;i++){const r=f(i/nu,j/nv);a.p.push(...r.p);a.n.push(...r.n);a.t.push(...r.t);a.u.push(...r.u);a.e.push(r.e)}
 for(let j=0;j<nv;j++)for(let i=0;i<nu;i++){const q=base+j*(nu+1)+i;a.idx.push(q,q+nu+1,q+1,q+1,q+nu+1,q+nu+2)}return a}
// a loop, not push(...b): the cylinder side alone has ~150 thousand indices, more arguments than one call takes
function merge(list){const a={p:[],n:[],t:[],u:[],e:[],idx:[]};const add=(d,s,off=0)=>{for(let i=0;i<s.length;i++)d.push(s[i]+off)};
 for(const b of list){const off=a.p.length/3;add(a.p,b.p);add(a.n,b.n);add(a.t,b.t);add(a.u,b.u);add(a.e,b.e);add(a.idx,b.idx,off)}return a}
const edgeFade=(s,t,w)=>Math.min(1,Math.min(s,1-s,t,1-t)/w);
const MESH={
 sphere:()=>grid(256,128,(s,t)=>{const th=t*Math.PI,ph=s*2*Math.PI,st=Math.sin(th);const n=[st*Math.sin(ph),Math.cos(th),st*Math.cos(ph)];
   return{p:n.map(x=>x*0.62),n,t:[Math.cos(ph),0,-Math.sin(ph)],u:[s,t],e:Math.min(1,st*4)}}),
 cube:()=>merge([[0,0,1],[1,0,0],[0,0,-1],[-1,0,0],[0,1,0],[0,-1,0]].map(N=>{const T=Math.abs(N[1])>0.5?[1,0,0]:[N[2],0,-N[0]];
   const B=[N[1]*T[2]-N[2]*T[1],N[2]*T[0]-N[0]*T[2],N[0]*T[1]-N[1]*T[0]];
   return grid(96,96,(s,t)=>({p:[0,1,2].map(k=>(N[k]*0.5+T[k]*(s-0.5)+B[k]*(0.5-t))*0.95),n:N,t:T,u:[s,t],e:edgeFade(s,t,0.035)}))})),
 cylinder:()=>{const R=0.48,Hh=0.62;const side=grid(256,96,(s,t)=>{const ph=s*2*Math.PI;const n=[Math.sin(ph),0,Math.cos(ph)];
   return{p:[n[0]*R,Hh-2*Hh*t,n[2]*R],n,t:[Math.cos(ph),0,-Math.sin(ph)],u:[s*2*Math.PI*R/(2*Hh),t],e:Math.min(1,Math.min(t,1-t)/0.04)}});
   const cap=sg=>grid(64,64,(s,t)=>{const x=(s-0.5)*2*R,z=(t-0.5)*2*R*sg;const rr=Math.hypot(x,z)/R;const k=rr>1?1/rr:1;
     return{p:[x*k,sg*Hh,z*k],n:[0,sg,0],t:[1,0,0],u:[s*2*R/(2*Hh),t*2*R/(2*Hh)],e:0}});return merge([side,cap(1),cap(-1)])},
 plane:()=>grid(256,256,(s,t)=>({p:[(s-0.5)*1.5,(0.5-t)*1.5,0],n:[0,0,1],t:[1,0,0],u:[s,t],e:edgeFade(s,t,0.02)})),
};
const REP={sphere:[2,1],cube:[1,1],cylinder:[1,1],plane:[1,1]};
const SIZE_UNITS={sphere:1.24,cube:0.95,cylinder:1.24,plane:1.5};       // model units across the visible size
function texFrom(img,key){const gl=V.gl;let t=V.tex[key];if(!t){t=V.tex[key]=gl.createTexture()}gl.bindTexture(gl.TEXTURE_2D,t);
 gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL,gl.NONE);gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,img);gl.generateMipmap(gl.TEXTURE_2D);
 gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.REPEAT);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.REPEAT);
 gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR_MIPMAP_LINEAR);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR);
 const an=gl.getExtension('EXT_texture_filter_anisotropic');if(an)gl.texParameterf(gl.TEXTURE_2D,an.TEXTURE_MAX_ANISOTROPY_EXT,8)}
function init(){const c=$('gl');const gl=c.getContext('webgl2',{antialias:true,preserveDrawingBuffer:true});if(!gl){$('v3msg').textContent='WebGL2 недоступен — 3D-просмотр выключен';return}
 V.gl=gl;const p=gl.createProgram();gl.attachShader(p,sh(gl,gl.VERTEX_SHADER,VS));gl.attachShader(p,sh(gl,gl.FRAGMENT_SHADER,FS));gl.linkProgram(p);
 if(!gl.getProgramParameter(p,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(p));V.prog=p;gl.enable(gl.DEPTH_TEST);gl.enable(gl.CULL_FACE);
 const saved=JSON.parse(localStorage.getItem('tileforge.v3')||'{}');for(const k of ['v3shape','v3rep','v3relief'])if(saved[k]!==undefined)$(k).value=saved[k];
 if(saved.v3print!==undefined)$('v3print').checked=saved.v3print;if(saved.v3auto!==undefined)$('v3auto').checked=saved.v3auto;
 const save=()=>{localStorage.setItem('tileforge.v3',JSON.stringify({v3shape:$('v3shape').value,v3rep:$('v3rep').value,v3relief:$('v3relief').value,v3print:$('v3print').checked,v3auto:$('v3auto').checked}));kick()};
 for(const k of ['v3shape','v3rep','v3relief','v3print','v3auto'])$(k).addEventListener('input',save);
 c.addEventListener('pointerdown',e=>{V.drag=[e.clientX,e.clientY];c.setPointerCapture(e.pointerId)});
 c.addEventListener('pointermove',e=>{if(!V.drag)return;V.ry+=(e.clientX-V.drag[0])*0.008;V.rx=Math.max(-1.5,Math.min(1.5,V.rx+(e.clientY-V.drag[1])*0.008));V.drag=[e.clientX,e.clientY];kick()});
 c.addEventListener('pointerup',()=>{V.drag=null;kick()});
 c.addEventListener('wheel',e=>{e.preventDefault();V.dist=Math.max(1.3,Math.min(6,V.dist*Math.exp(e.deltaY*0.001)));kick()},{passive:false});
 c.addEventListener('dblclick',()=>{V.rx=0.42;V.ry=0.55;V.dist=2.6;kick()});
 for(const k of ['laz','lel'])$(k).addEventListener('input',kick);
 new ResizeObserver(kick).observe(c);kick()}
function mul(a,b){const o=new Float32Array(16);for(let i=0;i<4;i++)for(let j=0;j<4;j++){let s=0;for(let k=0;k<4;k++)s+=a[k*4+j]*b[i*4+k];o[i*4+j]=s}return o}
function persp(f,asp,n,fa){const t=1/Math.tan(f/2);return new Float32Array([t/asp,0,0,0,0,t,0,0,0,0,(fa+n)/(n-fa),-1,0,0,2*fa*n/(n-fa),0])}
function rotY(a){const c=Math.cos(a),s=Math.sin(a);return new Float32Array([c,0,-s,0,0,1,0,0,s,0,c,0,0,0,0,1])}
function rotX(a){const c=Math.cos(a),s=Math.sin(a);return new Float32Array([1,0,0,0,0,c,s,0,0,-s,c,0,0,0,0,1])}
function trans(x,y,z){return new Float32Array([1,0,0,0,0,1,0,0,0,0,1,0,x,y,z,1])}
function params(){const shape=$('v3shape').value;const print=$('v3print').checked;
 if(print&&window.orcaSettings){const o=orcaSettings();const units=SIZE_UNITS[shape];const reps=Math.max(0.25,o.object_mm/o.tile_mm);
   // the tile keeps its millimetres on the model: around a sphere pi*D, pole to pole pi*D/2; around a closed
   // shape the count is rounded to whole tiles, otherwise the wrap would show a seam
   const k=shape==='sphere'?Math.PI/2:1,base=REP[shape];let ru=base[0]*reps*k;if(shape==='sphere'||shape==='cylinder')ru=Math.max(1,Math.round(ru));
   const sig=0.42*o.nozzle*o.filter*(V.texSize||512)/o.tile_mm;                 // the export's nozzle Gaussian, in preview texels
   return{shape,print,rep:[ru,base[1]*reps*k],disp:o.depth_mm/o.object_mm*units,blur:sig>0.3?Math.log2(2*sig):0,slope:o.depth_mm/o.tile_mm,
     note:`модель ${o.object_mm} мм · тайл ${o.tile_mm} мм · глубина ${o.depth_mm} мм · сопло ${o.nozzle}`}}
 const k=Number($('v3rep').value);const base=REP[shape];return{shape,print,rep:[base[0]*k,base[1]*k],disp:Number($('v3relief').value)*0.05,blur:0,note:''}}
function drawScene(w,h,P,clear){const gl=V.gl;if(!V.mesh[P.shape])V.mesh[P.shape]=build(MESH[P.shape]());
 gl.viewport(0,0,w,h);gl.clearColor(...clear);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);gl.useProgram(V.prog);
 const dz=V.dist*Math.max(1,h/w);const model=mul(rotX(V.rx),rotY(V.ry));const view=trans(0,0,-dz);const proj=persp(0.6,w/h,0.05,30);const mvp=mul(proj,mul(view,model));
 const U=n=>gl.getUniformLocation(V.prog,n);gl.uniformMatrix4fv(U('uMVP'),false,mvp);gl.uniformMatrix4fv(U('uM'),false,model);
 const az=Number(document.getElementById('laz').value)*Math.PI/180,el=Number(document.getElementById('lel').value)*Math.PI/180;
 gl.uniform3f(U('uL'),Math.cos(el)*Math.cos(az),Math.cos(el)*Math.sin(az),Math.sin(el));gl.uniform3f(U('uEye'),0,0,dz);   // the same light as the flat view
 gl.uniform1f(U('uDisp'),P.disp);gl.uniform1f(U('uBlur'),P.blur);gl.uniform1f(U('uSlope'),P.slope||0);gl.uniform1f(U('uFadeN'),P.shape==='sphere'?1:0);gl.uniform1f(U('uTex'),V.texSize||512);gl.uniform2f(U('uRep'),P.rep[0],P.rep[1]);gl.uniform1f(U('uPlastic'),P.print?1:0);gl.uniform1f(U('uNrm'),P.print?0.6:1.0);
 gl.uniform1f(U('uLod'),Math.max(0,Math.log2(V.texSize*Math.max(P.rep[0],P.rep[1])/256)));
 [['tC','COL'],['tN','NRM'],['tA','AO'],['tR','ROUGH'],['tH','HEIGHT']].forEach(([u,k],i)=>{gl.activeTexture(gl.TEXTURE0+i);gl.bindTexture(gl.TEXTURE_2D,V.tex[k]);gl.uniform1i(U(u),i)});
 const m=V.mesh[P.shape];gl.bindVertexArray(m.vao);gl.drawElements(gl.TRIANGLES,m.n,gl.UNSIGNED_INT,0);gl.bindVertexArray(null)}
function canvasVisible(){const c=$('gl');if(paused||document.hidden||document.visibilityState!=='visible'||!c)return false;const box=c.getBoundingClientRect(),style=getComputedStyle(c);return box.width>0&&box.height>0&&style.display!=='none'&&style.visibility!=='hidden'}
// The page can send frames faster than a machine without a video card draws them: they pile up, and everything on the screen waits for
// them longer and longer. So the next frame is sent when the one before it is drawn, and that is how long a frame takes.
function drawing(now){const gl=V.gl;if(!V.drawn)return false;if(gl.clientWaitSync(V.drawn.sync,0,0)===gl.TIMEOUT_EXPIRED)return true;
 V.took=now-V.drawn.at;gl.deleteSync(V.drawn.sync);V.drawn=null;return false}
function frame(now){V.raf=0;const gl=V.gl;if(!gl||!V.ready||!canvasVisible())return;if(drawing(now)){V.raf=requestAnimationFrame(frame);return}const c=$('gl');const dpr=Math.min(2,window.devicePixelRatio||1);
 const turning=$('v3auto').checked,wait=turning?V.pace.frame(V.took):0;const k=turning||V.drag?dpr*V.pace.fine:dpr;
 const w=Math.max(1,Math.round(c.clientWidth*k)),h=Math.max(1,Math.round(c.clientHeight*k));if(c.width!==w||c.height!==h){c.width=w;c.height=h}
 const P=params();if(turning&&!V.drag){V.ry+=Math.min(now-V.t0,50)*0.00025}V.t0=now;
 gl.bindFramebuffer(gl.FRAMEBUFFER,null);
 try{drawScene(w,h,P,[0.047,0.07,0.09,1])}catch(e){$('v3msg').textContent='3D: не вышло показать «'+P.shape+'»: '+e.message;console.error(e);return}
 V.drawn={sync:gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE,0),at:now};gl.flush();
 $('v3msg').textContent=P.note;
 if(!turning||!canvasVisible())return;
 const next=()=>{V.rest=0;if(!V.raf)V.raf=requestAnimationFrame(frame)};
 if(wait)V.rest=setTimeout(next,wait);else next()}
function kick(){if(!V.raf&&!V.rest&&V.gl&&canvasVisible()){V.pace.start();V.raf=requestAnimationFrame(frame)}}
let pendingMaps = null, activeMaps = null, attempted = false;
async function applyMaps() {
  if (!pendingMaps || pendingMaps === activeMaps || !canvasVisible()) return;
  if (!attempted) {
    attempted = true;
    try { init(); } catch(error) { $('v3msg').textContent = '3D: ' + error.message; }
  }
  if (!V.gl || !V.prog) return;
  const selected = pendingMaps;
  activeMaps = selected;
  const keys=['COL','NRM','AO','ROUGH','HEIGHT'];
  const images=await Promise.all(keys.map(key=>loadImg(selected[key]).catch(()=>null)));
  if (selected !== pendingMaps) return;
  if (images.some(image=>!image)) {
    $('v3msg').textContent = 'Не удалось прочитать карты для 3D-просмотра.';
    return;
  }
  keys.forEach((key,i)=>texFrom(images[i],key));
  V.texSize=images[0].width;
  V.ready=true;
  kick();
}
function update3D() { applyMaps().catch(error => { $('v3msg').textContent = '3D: ' + error.message; }); kick(); }
window.v3Maps = maps => { pendingMaps = maps; update3D(); };
window.v3Kick=kick;
window.v3Pause = hidden => {
  if (hidden) {
    cancelAnimationFrame(V.raf);
    clearTimeout(V.rest);
    V.raf = V.rest = 0;
  } else update3D();
};
document.addEventListener('visibilitychange',update3D);
window.addEventListener('resize',update3D);
$('modelPanel').addEventListener('toggle',update3D);
new ResizeObserver(update3D).observe($('gl'));

})();

function mapFile(url, name) {
  const prefix = 'data:image/png;base64,';
  if (!url?.startsWith(prefix)) throw new Error('В ответе нет карты «' + name + '».');
  const bytes = Uint8Array.from(atob(url.slice(prefix.length)), value => value.charCodeAt(0));
  return new File([bytes], name + '.png', {type: 'image/png'});
}

async function captureMaps(targetId, mode, previous) {
  while (recipeLoading || uploads.size) {
    await Promise.all([recipeLoading, ...uploads]);
  }
  if (recipeLoadError && recipe) throw recipeLoadError;
  if (!recipe) return previous;
  const key = recipeState(), size = Number($('psize').value);
  if (!explicitRecipe && !published && key === initialRecipe) return previous;
  if (published?.key === key && published.size === size && previous?.maps) return previous;
  const result = await requestFull(key, size);
  if (recipeState() !== key || Number($('psize').value) !== size || recipeLoading || uploads.size) {
    return captureMaps(targetId, mode, previous);
  }
  const files = Object.fromEntries(Object.entries(EXCHANGE_MAPS).map(([tag, name]) => [name, mapFile(result.maps?.[tag], name)]));
  published = {key, size, files};
  const height = transferHeight(key);
  return {...previous, maps: {...previous?.maps, ...files, ...(height ? {height: height.file} : {})}};
}

async function receiveMaps(packet) {
  const color = packet?.maps?.basecolor, height = packet?.maps?.height;
  const select = (file, old, own) => {
    if (!file || file === own) return null;
    return old?.file === file ? old : {file, url: URL.createObjectURL(file)};
  };
  let nextColor, nextHeight;
  try {
    nextColor = select(color, incoming.color, published?.files.basecolor);
    nextHeight = select(height, incoming.height, published?.files.height);
    if (nextColor === incoming.color && nextHeight === incoming.height) return;
    await Promise.all([nextColor, nextHeight].filter(Boolean).map(entry => loadImg(entry.url)));
    if (nextHeight && nextHeight !== incoming.height) {
      const header = new Uint8Array(await nextHeight.file.slice(0, 26).arrayBuffer());
      const image = await loadImg(nextHeight.url);
      nextHeight.canBuild = header[0] === 137 && header[1] === 80 && header[2] === 78 && header[3] === 71
        && header[24] === 16 && header[25] === 0 && nextHeight.file.size <= 34 * 1024 * 1024
        && image.naturalWidth >= 4 && image.naturalHeight >= 4
        && image.naturalWidth <= 4096 && image.naturalHeight <= 4096;
    }
  } catch (error) {
    if (nextColor !== incoming.color) releaseMap(nextColor);
    if (nextHeight !== incoming.height) releaseMap(nextHeight);
    throw error;
  }
  if (nextColor !== incoming.color) releaseMap(incoming.color);
  if (nextHeight !== incoming.height) releaseMap(incoming.height);
  incoming = {
    color: nextColor, height: nextHeight,
    heightRecipe: nextHeight === incoming.height ? incoming.heightRecipe : recipe ? recipeState() : null
  };
  showSource();
  previewMaps(recipeState());
  redrawOverlay();
  if (renderedMaps.COL) {
    await draw();
    window.v3Maps(maps);
  }
}

window.BBModeExchange = {
  capture: captureMaps,
  receive: receiveMaps,
  pause(hidden) {
    paused = hidden;
    window.v3Pause(hidden);
    if (!hidden) resume();
  }
};
