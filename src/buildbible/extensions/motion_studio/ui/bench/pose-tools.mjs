// All inputs are read from browser-selected files. No system paths or shell arguments cross the API.
function binary(text) {
  return Uint8Array.from(atob(text), c => c.charCodeAt(0));
}
async function glb(input) {
  const file = input.files[0];
  if (!file || file.size > 6 * 1024 * 1024) throw Error('Выбери два GLB до 6 МБ каждый.');
  const bytes = new Uint8Array(await file.arrayBuffer()), s = [];
  for (let i=0; i<bytes.length; i+=8192) s.push(String.fromCharCode(...bytes.subarray(i, i+8192)));
  return btoa(s.join(''));
}
async function json(input) {
  const file = input.files[0];
  if (!file || file.size > 10 * 1024 * 1024) throw Error('Выбери JSON до 10 МБ.');
  return JSON.parse(await file.text());
}
function download(name, bytes) {
  const url = URL.createObjectURL(new Blob([bytes]));
  const link = document.createElement('a');
  link.href = url; link.download = name;
  document.body.append(link); link.click(); link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
export function localTools({env, el, press, hint}) {
  const status = el('p', {class:'bn-muted',role:'status'}), details = el('div', {});
  let busy = false;
  const number = (label, value, min, max, step = 1) => el('input', {type:'number', value, min, max, step, 'aria-label':label});
  const file = (label, accept='.json') => el('input', {type:'file', accept, 'aria-label':label});
  const line = (label, input) => el('label', {class:'bn-lab-line'}, label, input);
  const group = (title, ...items) => el('details', {class:'bn-more'}, el('summary', {}, title), ...items);
  const name = msg => {status.textContent = msg;};
  async function run(read, done) {
    if (busy) return;
    busy = true;
    const project = env.pid();
    try {
      const args = await read();
      name('Жду очередь на этом ПК…');
      const result = await env.studio('motion_lab', {project, ...args});
      if (project !== env.pid() || !status.isConnected) return;
      if (done) done(result);
      if (result.base64) {
        download(result.name, binary(result.base64));
        name('Скачан ' + result.name + '. Проверь результат в движении.');
      }
    } catch (e) { name(e instanceof SyntaxError ? 'Проверь формат JSON.' : e.message); }
    finally { busy = false; }
  }

  const check = () => run(() => ({kind:'catalog'}), result => {
    details.replaceChildren(...result.tools.map(t => hint(t.title + ' · ' + (t.reason || (t.id === 'intent-retarget' ? 'Локальный перенос по двум файлам NPZ' : t.id === 'blender-foot-contact' ? 'Проверка опоры в разделе переходов' : t.available ? 'найден' : 'не найден')))),
      hint('GNM · ' + (result.gnm ? 'найден' : 'не найден')),hint('ARDY-Lite · ' + (result.ardy ? 'найден' : 'не найден')));
    name('Проверила установку. Для оценки качества нужен пробный дубль.');
  });
  const rig = file('Рука и персонаж', '.glb'), item = file('Предмет', '.glb');
  const grip = ['X','Y','Z'].map(k => number('Хват ' + k, .5, 0, 1, .01));
  const fingers = group('Хват · Handhold', hint('Только GLB со встроенными ресурсами. Пробу нужно просмотреть перед переносом.'),
    line('Персонаж с пальцами', rig), line('Предмет', item), hint('Хват по X, Y, Z в долях размера предмета'),
    el('div',{class:'bn-trace-xyz'},grip),
    press('Рассчитать хват', () => run(async () => ({kind:'handhold', hand:await glb(rig), item:await glb(item),
      grip:grip.map(n => n.valueAsNumber)}))));
  const track = file('Коэффициенты GNM'), mapping = file('Карта рига');
  const face = group('Лицо · Google GNM', hint('383 коэффициента головы GNM v4 в каждом кадре. С картой получишь веса морфов для Unity. Без неё доступны только каналы OpenXR для просмотра. Восемь каналов взгляда исключены.'),
    line('Запись GNM',track), line('Карта OpenXR → морфы рига',mapping),
    press('Получить веса лица', () => run(async () => ({kind:'gnm', track:await json(track),
      targets:mapping.files[0] ? await json(mapping) : null}))));

  const prompt = el('textarea', {'aria-label':'Движение ARDY',rows:3,maxlength:500,placeholder:'A person takes one step and stops.'});
  const count = number('Число кадров',60,30,300), seed = number('Вариант ARDY',7,0,2147483647);
  const native = file('Ограничения ARDY');
  const marks = [], list = el('div', {});
  const kind = el('select', {'aria-label':'Что закрепить',on:{change:() => update()}},
    [['fullbody','Поза целиком'],['left-hand','Левая кисть'],['right-hand','Правая кисть'],['left-foot','Левая стопа'],['right-foot','Правая стопа'],['root2d','Путь по полу']]
      .map(([value,label]) => el('option',{value},label)));
  const at = number('Кадр исходника',0,0,299), to = number('Кадр нового дубля',0,0,299);
  const x = number('Путь X',0,-100,100,.01), z = number('Путь Z',0,-100,100,.01);
  const frame = el('div', {},line('Кадр предыдущего дубля', at)), path = el('div',{},line('X, м',x),line('Z, м',z));
  const update = () => { frame.hidden = kind.value === 'root2d'; path.hidden = !frame.hidden; };
  update();
  let poses;
  function paint() {
    list.replaceChildren(...marks.map((m,i) => press(m.label + ' ×', () => { marks.splice(i,1); paint(); },{hint:'Убрать ограничение'})));
  }
  function mark() {
    const n = at.valueAsNumber, m = to.valueAsNumber;
    if (!to.checkValidity() || !Number.isInteger(m) || m >= count.valueAsNumber) return name('Укажи кадр внутри нового дубля.');
    const rule = {type:kind.value, frame_indices:[m]};
    if (kind.value === 'root2d') {
      if (![x,z].every(f => Number.isFinite(f.valueAsNumber) && f.checkValidity())) return name('Проверь координаты.');
      rule.root_2d = [[x.valueAsNumber,z.valueAsNumber]];
    } else {
      if (!poses?.root_positions[n]) return name('Сначала сделай дубль и выбери существующий кадр.');
      rule.root_positions = [poses.root_positions[n]];
      rule.local_joints_rot = [poses.local_joints_rot[n]];
    }
    marks.push({rule, label:kind.selectedOptions[0].textContent + ' · ' + (rule.root_2d ? rule.root_2d[0].join(', ') : n) + ' → ' + m});
    paint(); name('Ограничение добавлено. Можно изменить описание и вариант.');
  }
  async function ask() {
    const base = native.files[0] ? await json(native) : [];
    if (!Array.isArray(base)) throw Error('В файле нужен список ограничений SOMA30.');
    return {kind:'ardy',prompt:prompt.value,frames:count.valueAsNumber,seed:seed.valueAsNumber,
      constraints:[...base,...marks.map(m=>m.rule)]};
  }
  const motion = group('Тело · ARDY-Lite',hint('Описание движения по-английски. Результат — GLB с анимацией SOMA30, 30 кадров/с.'),
    prompt,line('Кадров',count),line('Вариант',seed),line('Условия из файла',native),
    hint('Закрепи позу из предыдущего дубля или задай путь до первой генерации.'),kind,frame,path,line('Кадр нового дубля',to),
    press('Добавить условие',mark),list,press('Скачать условия',async () => {
      try { download('constraints.json',JSON.stringify((await ask()).constraints)); } catch (e) { name(e.message); }
    }), press('Создать движение', () => run(ask, result => { poses=result.poses; at.max=poses.root_positions.length-1; })));
  return group('Инструменты анимации',press('Проверить установку',check), details, fingers, group('Перенос · Intent Retarget',hint('Учебные движения из локального набора. Свои NPZ обрабатываются локальной командой intent.'),press('Получить примеры переноса',()=>run(()=>({kind:'intent-demo'})))),face, motion, status);
}
