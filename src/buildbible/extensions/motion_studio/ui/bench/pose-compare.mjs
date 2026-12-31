// Offline comparison only. An imported prediction is never played by a controller.
const fields = [['predicted','ML-Agents PPO'], ['hermite','Эрмит'], ['smoothstep','Плавное сглаживание'], ['linear','Линейно']];
const f = (v, digits=2) => Number.isFinite(v) ? v.toFixed(digits).replace('.', ',') : '—';

function measured(row, channel) {
  if (channel.kind === 'blendshape') return row.sample?.blendshapes?.[channel.name];
  const p = row.after[channel.name];
  if (!Array.isArray(p)) return;
  const [x,y,z,w] = p.slice(3);
  return Math.asin(Math.max(-1, Math.min(1,2*(y*z-w*x)/(x*x+y*y+z*z+w*w))))*180/Math.PI;
}

export function checkedTransition(trace, report) {
  const {channel, fromFrame:a, toFrame:b, samples} = report;
  if (!/-transition\/1$/.test(report.schema) || report.actor !== trace.actor || !['joint-angle','blendshape'].includes(channel?.kind) ||
      typeof channel.name !== 'string' || (channel.kind === 'joint-angle' && channel.component !== 'pitch-elevation-of-local-z') ||
      !Number.isInteger(a) || !Number.isInteger(b) || b-a < 2 || b-a > 300 || !Array.isArray(samples) || samples.length !== b-a+1)
    throw Error('Для этой записи нужен отчёт того же персонажа и канала.');
  const start = trace.rows.findIndex(r=>r.id===a);
  if (start < 0) throw Error('Нет первого кадра.');
  const errors = Object.fromEntries(fields.map(([k])=>[k,0]));
  let n = 0;
  samples.forEach((s,i) => {
    const row = trace.rows[start+i];
    if (!row || row.id !== a+i || row.id !== s.frame || !Number.isFinite(s.time) || Math.abs(row.time-s.time) > .0001 ||
        !Number.isFinite(s.u) || s.u < 0 || s.u > 1 || (i && s.u < samples[i-1].u) ||
        fields.some(([k]) => !Number.isFinite(s[k]) || Math.abs(s[k])>1000))
      throw Error('Кадры или время перехода не совпадают.');
    const actual = measured(row,channel), edge = !i || i === samples.length-1;
    if (actual == null && !edge && s.reference == null) return;
    if (!Number.isFinite(actual) || !Number.isFinite(s.reference) || Math.abs(s.reference-actual)>.0001 ||
        edge && fields.some(([k])=>Math.abs(s[k]-actual)>.0001))
      throw Error('Веса или углы отличаются от исходной записи. Открой тот же дубль.');
    if (edge) return;
    for (const [k] of fields) errors[k] += (s[k]-actual)**2;
    n++;
  });
  return {start,n,errors:Object.fromEntries(fields.map(([k])=>[k,n?Math.sqrt(errors[k]/n):null]))};
}

function plot(canvas, samples, key, current) {
  const ctx=canvas.getContext('2d'), w=canvas.width, h=canvas.height;
  const values=samples.flatMap(s=>[s.reference,s[key]]).filter(Number.isFinite);
  const lo=Math.min(...values), span=Math.max(.0001,Math.max(...values)-lo);
  const x=i=>12+(w-24)*i/(samples.length-1), y=v=>h-12-(h-24)*(v-lo)/span;
  ctx.fillStyle='#101b23';ctx.fillRect(0,0,w,h);
  function stroke(col, pts) {
    ctx.strokeStyle=col; ctx.lineWidth=3; ctx.beginPath(); let prev=false;
    for (const p of pts) { if(p)ctx[prev?'lineTo':'moveTo'](...p); prev=!!p; }
    ctx.stroke();
  }
  for(const [col,k] of [['#f2b559','reference'],['#59d5c7',key]])
    stroke(col,samples.map((s,i)=>Number.isFinite(s[k])?[x(i),y(s[k])]:null));
  if (current >=0 && current<samples.length) stroke('#bacee0',[[x(current),0],[x(current),h]]);
}

export function diagnostics({el,press,hint,env,trace,seek,select,projectPath,face}) {
  const source = el('input',{type:'file',accept:'.json','aria-label':'Файл проверки движения',hidden:true,
    on:{change:async e=>{
      const file=e.target.files[0];e.target.value='';
      if (!file) return;
      try {
        if (file.size>8*1024*1024) throw Error('Выбери JSON до 8 МБ.');
        show(JSON.parse(await file.text()));
      } catch(err){status.textContent=err.message;}
    }}});
  let index=0, bone='', first=0, last=Math.min(9,trace.rows.length-1), refresh=()=>{}, pending=false;
  const status=hint(), output=el('div',{}), marks=hint();
  const pins=new Set(), pinned=hint();
  const pin=press('Закрепить кадр',()=>{
    const id=trace.rows[index].id;
    if (pins.has(id)) pins.delete(id); else pins.add(id);
    displayPins();
    status.textContent='';
  });
  function displayPins() {
    pin.textContent=pins.has(trace.rows[index].id)?'Снять закрепление':'Закрепить кадр';
    pinned.textContent=pins.size?'Ключи этого дубля · '+[...pins].sort((a,b)=>a-b).join(', '):'Закрепи касание, паузу или удар до расчёта. Метки действуют, пока открыт дубль.';
  }
  function crossesPin(a,b) {
    for (const id of pins) if (a<id && id<b) {
      status.textContent='Раздели переход в закреплённом кадре '+id+'.';
      return true;
    }
    return false;
  }
  const floor=el('input',{type:'number',step:.001,'aria-label':'Высота пола Unity, м',placeholder:'По настройке проекта'});
  const choice=el('select',{'aria-label':'Канал перехода'},el('option',{value:'joint-angle'},'Наклон выбранной кости'),
    el('option',{value:'blendshape'},'Выбранный морф лица'));
  function display() {marks.textContent='Границы · '+trace.rows[first].id+' → '+trace.rows[last].id;}
  function show(report) {
    if (/-foot-contact\/1$/.test(report.schema)) {
      if (report.actor!==trace.actor || !Array.isArray(report.samples) || !report.samples.length ||
          report.samples.length>trace.rows.length) throw Error('Проверь персонажа и запись опоры.');
      const byId = new Map(trace.rows.map((r,i)=>[r.id,i]));
      const footRows = new Map();
      for(const row of report.samples){
        const i=byId.get(row.frame), here=trace.rows[i];
        if (!here || here.sample?.stamp!==row.stamp || !Number.isFinite(row.time_s) || Math.abs(here.time-row.time_s)>.0001 ||
            footRows.has(i) || !row.feet?.left || !row.feet?.right) throw Error('Опоры относятся к другому дублю.');
        footRows.set(i,row.feet);
      }
      const here=hint();
      output.replaceChildren(hint('Foot Contact · Y пола '+f(report.floor_y_m,3)+' м · полоса '+f(report.band_mm)+' мм'),here);
      for (const [key,label] of [['left','Слева'],['right','Справа']]) {
        const rows=[...footRows].filter(([,v])=>Number.isFinite(v[key].slide_mm));
        const worst=rows.sort((a,b)=>b[1][key].slide_mm-a[1][key].slide_mm)[0];
        if (worst) output.append(press(label+' · '+f(worst[1][key].slide_mm)+' мм · '+trace.rows[worst[0]].id,()=>seek(worst[0])));
      }
      output.append(hint('Сдвиг измеряется между совпавшими точками опоры. При отрыве лапы замера может не быть.'));
      refresh=()=>{ const feet=footRows.get(index);
        here.textContent=feet ? ['left','right'].map(k=>f(feet[k].slide_mm)).join(' / ')+' мм за кадр' : 'Нет замера'; };
    } else {
      const {start,errors,n}=checkedTransition(trace,report);
      if (crossesPin(report.fromFrame, report.toFrame)) return;
      const {samples,channel}=report, isFace=channel.kind==='blendshape';
      const canvas=el('canvas',{width:496,height:210,'aria-label':'Сравнение перехода и исходных кадров'});
      const here=hint(), tools=el('div',{class:'bn-acts'}), buttons=[];
      let mode='predicted';
      refresh=()=>{
        plot(canvas,samples,mode,index-start);
        buttons.forEach(([k,b])=>b.setAttribute('aria-pressed',String(k===mode)));
        const sample=samples[index-start];here.textContent=sample?'Исходник '+f(sample.reference)+' · вариант '+f(sample[mode]):'За пределами перехода';
      };
      for (const [k,title] of fields) {
        const button=press(title+' · '+f(errors[k],3),()=>{mode=k;refresh();});
        tools.append(button);buttons.push([k,button]);
      }
      output.replaceChildren(hint(channel.name+' · '+report.fromFrame+'–'+report.toFrame),canvas,
        hint('Охра — исходник, бирюза — вариант. Ошибка на '+n+' промежуточных кадрах в '+(isFace?'процентных пунктах.':'градусах.')),
        tools,here,press('К началу перехода',()=>seek(start)));
      if (isFace) output.append(press('Перенести вариант в правки лица',()=>{
        if (crossesPin(report.fromFrame, report.toFrame)) return;
        face.applyTransition(channel.name, start, samples, mode); status.textContent='Изменены только промежуточные веса. Выгрузи их в разделе лица.';
      }));
      else output.append(hint('Это наклон одной оси. Используй его для проверки темпа. Вращение всего скелета не меняется.'));
      first=start;
      last=start+samples.length-1;
      choice.value=channel.kind;
      display();
      if (isFace) { seek(start); face.selectChannel(channel.name); }
      else select(channel.name,start);
    }
    refresh();status.textContent='';
  }
  async function run(kind) {
    if (pending) return;
    if (!projectPath) {status.textContent='Для расчёта выбери «Записи проекта». Локальный файл остаётся в браузере.';return;}
    pending = true;
    try {
      const data={project:env.pid(),kind,actor:trace.actor,path:projectPath};
      if (kind==='transition'){
        data.fromFrame=trace.rows[first].id;data.toFrame=trace.rows[last].id;
        if(data.toFrame-data.fromFrame<2||data.toFrame-data.fromFrame>300)throw Error('Выбери от 2 до 300 шагов.');
        if (crossesPin(data.fromFrame,data.toFrame)) return;
        data.protectedFrames=[...pins];
        data.channel={kind:choice.value,name:choice.value==='blendshape'?face.channel():bone};
        if(!data.channel.name) throw Error('Выбери измеренный морф лица.');
      }else if(floor.value!=='')data.floor=floor.valueAsNumber;
      status.textContent='Идёт расчёт на ПК…';
      const out=await env.studio('motion_lab',data);
      if(output.isConnected && data.project===env.pid())show(out.report);
    } catch(e){status.textContent=e.message;}finally{pending=false;}
  }
  const panel=el('details',{class:'bn-more'},el('summary',{},'Переходы и проверка опоры'),
    hint('ML-Agents подбирает темп между двумя кадрами. Сравни его с обычными кривыми. Для обучения нужны другие фрагменты записи.'),
    choice,marks,el('div',{class:'bn-acts'},press('От кадра',()=>{first=index;display();}),press('До кадра',()=>{last=index;display();})),
    pinned,el('div',{class:'bn-acts'},pin,press('Сравнить переходы',()=>run('transition'))),el('label',{class:'bn-lab-line'},'Высота пола Unity, м',floor),
    el('div',{class:'bn-acts'},press('Проверить лапы в Blender',()=>run('foot')),press('Открыть отчёт',()=>source.click())),source,status,output);
  display();
  panel.hidden = !trace.measured;
  return {panel,render(i,k){index=i;bone=k;displayPins();refresh();}};
}
