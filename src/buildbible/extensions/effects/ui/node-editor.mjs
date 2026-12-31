import { compileFlow, emptyFlow, signal, spec, validateFlow } from './flow.mjs';
import { newDrawn, N, uid } from './effect.mjs';

export const names = { wind:'Ветер', gravity:'Гравитация', turbulence:'Турбулентность', vortex:'Вихрь', floor:'Столкновение', size:'Размер', color:'Цвет', opacity:'Прозрачность', curve:'Кривая', wave:'Волна' };
const labels = { x:'X', y:'Y', z:'Z', g:'Ускорение', power:'Сила', frequency:'Частота', speed:'Вращение', level:'Пол Y', bounce:'Отскок', friction:'Трение', start:'Начало', mid:'Середина', end:'Конец', phase:'Фаза',
  particleCount:'Количество', particleLife:'Жизнь, с', particleSpeed:'Скорость', emissionDuration:'Выпуск, с', particleSpread:'Конус, °', emitterRadius:'Радиус', particleSize:'Размер', gravity:'Гравитация', drag:'Сопротивление', seed:'Семя' };
const isCloud = l => ['mesh3d','burst3d'].includes(l?.renderMode);
const defaults = type => ['color','size','opacity','curve','wave'].includes(type) ? 'life' : 'one';

export function insert(flow, type, id, selected) {
  const target = flow.nodes.find(n => n.id === selected);
  const params = Object.fromEntries(Object.entries(spec.params[type]).map(([k,v]) => [k, Array.isArray(v) ? v[2] : v]));
  const n = { id, type, enabled:true, params, drive:defaults(type) };
  if (signal(type)) {
    const dst = target || flow.nodes.find(node => node.id === flow.output);
    if (!dst) throw new Error('Сначала добавь ноду частиц, например «Размер».');
    n.drive = dst.drive === 'one' ? 'life' : dst.drive;
    dst.drive = id;
  } else {
    n.from = flow.output; flow.output = id;
  }
  flow.nodes.push(n);
}

export function remove(flow, id) {
  const old = flow.nodes.find(n => n.id === id);
  if (!old) return;
  flow.nodes = flow.nodes.filter(n => n !== old);
  for (const n of flow.nodes) {
    if (n.from === id) n.from = old.from;
    if (n.drive === id) n.drive = old.drive;
  }
  if (flow.output === id) flow.output = old.from;
}

const tag = (name, cls, text) => {
  const item = document.createElement(name);
  if (cls) item.className = cls;
  if (text !== undefined) item.textContent = text;
  return item;
};
function button(text, title, action) {
  const b = tag('button','k-btn is-small',text);
  b.title = title; b.type = 'button'; b.onclick = action;
  return b;
}
function select(label, entries, value, change) {
  const s = tag('select','k-input');
  s.setAttribute('aria-label', label);
  for (const [k,v] of entries) s.add(new Option(v,k));
  s.value = value; s.onchange = () => change(s.value);
  return s;
}
const svg = name => document.createElementNS('http://www.w3.org/2000/svg',name);
export function nodeEditor(app) {
  const node = tag('section','k-panel ef-flow'), bar = tag('div','ef-flow-bar');
  const board = tag('div','ef-flow-board'), paper = tag('div','ef-flow-paper'), wires = svg('svg');
  const note = tag('span','ef-flow-note'), addLayer = button('+ Эмиттер','Создать слой объёмных частиц', () => {
    app.add(effect => newDrawn(effect,'mesh3d','Частицы')); focus(app.chosen);
  });
  node.hidden = true; node.setAttribute('aria-label','Ноды частиц');
  note.setAttribute('role','status');
  node.append(bar,board); board.append(paper);
  let current = '', selected = '', stamp = '', waiting = null, type = 'wind', reveal = '', drag = null;
  let locations = new Map(), ports = new Map(), links = [];
  const layer = () => app.now().effect.layers.find(l => l.id === current && isCloud(l));
  function focus(id) {
    const l = app.now().effect.layers.find(l => l.id === id && isCloud(l)) || app.now().effect.layers.find(l => isCloud(l) && l.flow) || app.now().effect.layers.find(isCloud);
    current = l?.id || ''; selected = ''; stamp = ''; locations.clear(); waiting = null; note.textContent = '';
    board.scrollLeft = board.scrollTop = 0;
    if (l) app.choose(l.id);
    app.show();
  }
  function change(edit, next = selected) {
    if (app.locked() || !layer()) return;
    try {
      const flow = structuredClone(layer().flow || emptyFlow());
      edit(flow); validateFlow(flow, layer().renderMode);
      if (app.edit(() => { if (flow.nodes.length) layer().flow = flow; else delete layer().flow; })) {
        selected = next; note.textContent = ''; stamp = ''; waiting = null;
      }
    } catch (e) { note.textContent = e.message; stamp = ''; app.show(); }
  }
  function connect(id, port, src) {
    change(f => { if (id === 'sink') f.output = src; else f.nodes.find(n => n.id === id)[port] = src; }, id);
  }
  function line(a,b) {
    const path = svg('path'), d = Math.max(26, Math.abs(b.x-a.x)*.46);
    path.setAttribute('d', 'M'+a.x+' '+a.y+' C'+(a.x+d)+' '+a.y+' '+(b.x-d)+' '+b.y+' '+b.x+' '+b.y);
    wires.append(path);
    return path;
  }
  function point(el) {
    const b = paper.getBoundingClientRect(), r = el.getBoundingClientRect();
    return { x:r.left-b.left+r.width/2, y:r.top-b.top+r.height/2 };
  }
  function draw() {
    wires.replaceChildren();
    for (const [src,target,p] of links) {
      const a = ports.get(src), b = ports.get(target+':'+p);
      if (a && b) line(point(a),point(b)).classList.toggle('is-signal',p === 'drive');
    }
  }
  function pick(id) {
    selected = id;
    for (const card of paper.querySelectorAll('article')) card.classList.toggle('is-picked',card.dataset.id === id);
  }
  function socket(card, id, port, value, sig) {
    const output = !port;
    const dot = button('',(output ? 'Выход' : 'Вход')+' · '+(sig?'Число':'Частицы')+' · '+card.dataset.name,() => {
      if (output) { if (dot.dataset.dragged) { delete dot.dataset.dragged; return; } waiting = id; note.textContent = 'Выбери вход того же цвета'; }
      else if (waiting) { const src = waiting; waiting = null; connect(id, port, src); }
    });
    dot.className = 'ef-port '+(output?'is-out':'is-in')+(sig?' is-signal':'');
    dot.setAttribute('aria-label',dot.title); dot.disabled = app.locked();
    dot.dataset.target = id; dot.dataset.slot = port;
    ports.set(output ? id : id+':'+port, dot);
    if (output) dot.onpointerdown = e => {
      if (e.button !== 0 || drag) return;
      delete dot.dataset.dragged;
      drag = {src:id, el:dot, start:point(dot), pointer:e.pointerId};
      dot.setPointerCapture(e.pointerId);
    };
    else links.push([value,id,port]);
    return dot;
  }
  function field(card,key,value,range,update) {
    const row = tag('label','ef-flow-param',labels[key]), input = tag('input','k-input');
    input.type = Array.isArray(range) ? 'number' : 'color'; input.value = value;
    input.setAttribute('aria-label',card.dataset.name+' · '+labels[key]);
    if (Array.isArray(range)) {
      input.min = range[0]; input.max = range[1];
      input.step = ['particleCount','seed','particleSpread'].includes(key) ? '1' : 'any';
    }
    input.onchange = () => {
      if (!input.value || !input.checkValidity()) { input.value = value; note.textContent = 'Диапазон от '+input.min+' до '+input.max; return; }
      update(input.type === 'color' ? input.value : Number(input.value));
    };
    row.append(input); card.append(row);
  }
  function paint() {
    if (node.hidden) return;
    const all = app.now().effect.layers.filter(isCloud);
    if (!app.chosen && all.length) focus();
    if (!layer() || (isCloud(app.layer()) && app.chosen !== current)) {
      const id = isCloud(app.layer()) ? app.chosen : all[0]?.id || '';
      if (current !== id) focus(id);
    }
    const l = layer(), flow = l?.flow || emptyFlow();
    const key = JSON.stringify([all.map(m => [m.id,m.name]),current,l,app.locked()]);
    if (stamp === key) return;
    stamp = key; ports.clear(); links = []; drag = null;
    paper.replaceChildren(wires); wires.replaceChildren();
    const choose = select('Слой частиц',all.map(m => [m.id,m.name]),current,focus);
    const kind = select('Тип ноды',Object.entries(names),type,v => { type=v; });
    const plus = button('+ Нода','Добавить ноду',() => {
      const id = uid(); reveal = id;
      change(f => insert(f,type,id,selected),id);
    });
    const fit = button('Разложить','Упорядочить ноды',()=>{ locations.clear(); stamp=''; board.scrollLeft=board.scrollTop=0; paint(); });
    const expand = button(node.classList.contains('is-large')?'Свернуть':'Расширить','Изменить высоту графа',()=>{
      node.classList.toggle('is-large'); stamp=''; paint();
    });
    plus.disabled = !l || app.locked() || flow.nodes.length >= spec.limit;
    addLayer.disabled = app.locked();
    bar.replaceChildren(choose,kind,plus,fit,expand,addLayer,note);
    if (!l) { note.textContent = 'Добавь эмиттер или выбери эффект с частицами.'; return; }
    if (!flow.nodes.length && !note.textContent) note.textContent = 'Добавь ноду между эмиттером и выходом.';
    const plan = compileFlow(flow);
    const stream = flow.nodes.filter(n=>!signal(n.type)), drivers = flow.nodes.filter(n=>signal(n.type));
    const label = n => names[n.type]+' '+(flow.nodes.indexOf(n)+1);
    const inputs = [['source','Эмиттер'],...stream.map(n=>[n.id,label(n)])];
    const signals = [['life','Возраст'],['random','Случайно'],['one','Постоянно'],...drivers.map(n=>[n.id,label(n)])];
    const cards = [];
    function cardOf(id,title,x,y,sig=false) {
      const card = tag('article','ef-flow-card'), head = tag('div','ef-flow-head');
      card.dataset.id=id; card.dataset.name=title; head.append(tag('strong','',title));
      card.classList.toggle('is-picked',id===selected);
      card.classList.toggle('is-signal',sig);
      card.onpointerdown = () => pick(id);
      const pos = locations.get(id) || {x,y};
      card.style.left=pos.x+'px'; card.style.top=pos.y+'px';
      head.onpointerdown = e => {
        if (e.button!==0 || e.target.closest('button') || drag) return;
        head.setPointerCapture(e.pointerId);
        drag={card,pointer:e.pointerId,x:e.clientX-card.offsetLeft,y:e.clientY-card.offsetTop};
      };
      card.append(head);
      if (id!=='sink') head.append(socket(card,id,'',null,sig));
      paper.append(card); cards.push(card);
      return card;
    }
    function inlet(card,id,port,value) {
      const sig = port==='drive', row = tag('div','ef-flow-in');
      const menu = select((sig?'Управление':'Поток')+' · '+card.dataset.name,(sig?signals:inputs).filter(([k])=>k!==id),value,v=>connect(id,port,v));
      row.append(socket(card,id,port,value,sig),menu);
      card.append(row);
    }
    const src = cardOf('source','Эмиттер',18,18);
    for (const k of ['particleCount','particleLife','emissionDuration','particleSpeed','particleSpread','emitterRadius','particleSize','gravity','drag','seed']) {
      const range = N[k];
      field(src,k,l[k],[range[4],range[5]],value=>app.edit(()=>{ layer()[k]=value; }));
    }
    const order = [];
    for (let id=flow.output;id!=='source';id=plan.nodes.get(id).from) order.unshift(plan.nodes.get(id));
    order.push(...stream.filter(n=>!plan.used.has(n.id)));
    for (const n of [...order,...drivers]) {
      const sig = signal(n.type), idx = (sig?drivers:order).indexOf(n);
      const card = cardOf(n.id,label(n),218+idx*201,sig?304:18,sig);
      const head = card.firstChild;
      const modify = edit => change(f=>edit(f.nodes.find(m=>m.id===n.id)),n.id);
      const enabled = button(n.enabled?'●':'○',n.enabled?'Отключить ноду':'Включить ноду',()=>modify(m=>{m.enabled=!m.enabled;}));
      enabled.setAttribute('aria-pressed',String(n.enabled));
      head.append(enabled,button('×','Удалить ноду',()=>change(f=>remove(f,n.id),'')));
      if (!sig) inlet(card,n.id,'from',n.from);
      inlet(card,n.id,'drive',n.drive);
      for (const [k,range] of Object.entries(spec.params[n.type])) field(card,k,n.params[k],range,v=>modify(m=>{m.params[k]=v;}));
      if (!plan.used.has(n.id)) card.append(tag('small','','Не подключена к выходу'));
      else if (!n.enabled) card.append(tag('small','','Отключена'));
    }
    const sink = cardOf('sink','Выход',218+stream.length*201,18);
    inlet(sink,'sink','output',flow.output);
    sink.append(tag('small','',l.renderMode==='mesh3d'?'Объёмные частицы':'Спрайтовые частицы'));
    for (const control of paper.querySelectorAll('select,input,button')) control.disabled=app.locked();
    extent(); draw();
    if (reveal) {
      const card=cards.find(c=>c.dataset.id===reveal);
      if (card) {board.scrollLeft=card.offsetLeft-board.clientWidth+card.offsetWidth+20; board.scrollTop=card.offsetTop-15;}
      reveal='';
    }
  }
  function extent() {
    let w=0,h=0;
    for (const c of paper.querySelectorAll('article')) {
      w=Math.max(w,c.offsetLeft+c.offsetWidth+30); h=Math.max(h,c.offsetTop+c.offsetHeight+25);
    }
    paper.style.width=w+'px'; paper.style.height=h+'px';
  }
  paper.onpointermove = e => {
    if (drag?.pointer !== e.pointerId) return;
    if (drag.card) {
      const x=Math.max(14,e.clientX-drag.x), y=Math.max(10,e.clientY-drag.y);
      drag.card.style.left=x+'px'; drag.card.style.top=y+'px';
      locations.set(drag.card.dataset.id,{x,y}); extent(); draw();
    } else {
      draw(); const b=paper.getBoundingClientRect();
      line(drag.start,{x:e.clientX-b.left,y:e.clientY-b.top});
    }
  };
  paper.onpointerup = e => {
    if (drag?.pointer!==e.pointerId) return;
    const dst=document.elementFromPoint(e.clientX,e.clientY)?.closest('.ef-port.is-in');
    if (drag.src && dst) { drag.el.dataset.dragged = '1'; connect(dst.dataset.target,dst.dataset.slot,drag.src); waiting=null; }
    drag=null; draw();
  };
  paper.onpointercancel = () => {drag=null; draw();};
  board.onkeydown = e => { if (['Backspace','Delete'].includes(e.key)) e.stopPropagation(); };
  return {node,focus,paint};
}
