/* One local owner inbox: data is text; no feedback can execute an operation. */
(() => {
  'use strict';
  // A complaint (issue) gathers messages about one trouble; a message (observation) is what one person or agent saw.
  const CATEGORIES = {bug:'Ошибка',instability:'Работает через раз',ux:'Неудобный экран',automation:'Лишняя ручная работа',tool:'Инструмент',documentation:'Документы',integration:'Связь между программами',performance:'Медленно',idea:'Идея'};
  const STATUS = {NEW:'Новая',TRIAGE:'Разбираемся',NEEDS_INFO:'Нужно уточнить',PROPOSED:'Есть предложение',OWNER_REVIEW:'Ждёт вас',APPROVED:'Предложение одобрено',DEFERRED:'Отложена',REJECTED:'Отклонена',LINKED:'Есть задача',VERIFIED:'Исправление проверено',RESOLVED:'Решена',EXTERNAL:'Причина не у нас',DUPLICATE:'Объединена с другой',REOPENED:'Открыта снова'};
  const IMPACT = {unknown:'Не указано',blocker:'Работа стоит',slowdown:'Замедляет работу',minor:'Мелочь',suggestion:'Можно лучше'};
  const TARGET_KINDS={tool:'Инструмент',skill:'Навык агента',project_rule:'Правило проекта',harness:'Программа, в которой работает агент',workflow:'Порядок работы',docs:'Документ',canonical_source:'Главный источник сведений'};
  const CONFIDENCES={unknown:'Не указано',fact:'Есть факты',reproduction:'Удалось повторить'};
  const REPRODUCTIONS={unknown:'Не проверяли',observed:'Видели, но не повторяли',reproduced:'Удалось повторить',not_reproduced:'Повторить не удалось'};
  const EXPOSURES={unknown:'Не указано',exercised:'Да, помеха могла проявиться',not_exercised:'Нет, до неё не дошло'};
  const BASELINE_SIGNALS={unknown:'Не указано',present:'Помеха была',absent:'Помехи не было'};
  const AFTER_SIGNALS={...BASELINE_SIGNALS,reduced:'Помеха стала меньше'};
  const SUCCESS_TARGETS={absent:'Помехи больше нет',reduced_or_absent:'Помехи нет или она стала меньше'};
  const COMPARE_OUTCOMES={inconclusive:'Пока непонятно: данных мало',still_present:'Помеха осталась',reported_reduced:'Помеха стала меньше',reported_absent:'Помехи больше нет',reported_regression:'Исправление сломало другое',ordinary_checks_failed:'Проверки проекта не прошли'};
  const GUARD_OUTCOMES={unknown:'Не проверяли',passed:'Остальное работает',failed:'Остальное сломалось'};
  const CONDITIONS_MATCH={unknown:'Не указано',same:'Те же условия',changed:'Условия другие'};
  const ACTIONS = {triage:'Начать разбираться',needs_info:'Попросить уточнить',defer:'Отложить',reject:'Отклонить',external:'Причина не у нас',reopen:'Вернуть к разбору',merge:'Объединить с другой жалобой',split:'Выделить часть сообщений в отдельную жалобу'};
  const DID = {report:'пришло сообщение',clarify:'добавлено уточнение',triage:'начали разбираться',needs_info:'попросили уточнить',defer:'отложена',reject:'отклонена',external:'причина не у нас',reopen:'открыта снова',merge:'объединена',split:'разделена',propose:'записано предложение',approve:'предложение одобрено',link:'связана с задачей',reserve_create:'задача создаётся',create_task:'создана задача',compare_result:'записано сравнение до и после',verify_result:'исправление проверено',resolve_result:'закрыта',reopen_result:'открыта снова',analysis_take:'агент взялся разобрать',analysis_release:'агент закончил разбор'};
  const TASK = {open:'открыта',in_progress:'в работе',active:'в работе',returned:'на доработке',awaiting_review:'ждёт приёмки',review:'ждёт приёмки',accepted:'принята',done:'сделана',cancelled:'отменена',conflict:'двое исполнителей',free:'никто не взял',blocked:'стоит',backlog:'в очереди',unknown:'неизвестно'};
  const who = id => id==='owner'?'вы':String(id||'').startsWith('agent:')?'агент '+String(id).slice(6):String(id||'');
  /** Whoever is written in the filter, as the journal calls them. */
  const actorOf = name => {const n=name.trim();return /^(я|вы|owner)$/i.test(n)?'owner':n.startsWith('agent:')?n:'agent:'+n.replace(/^агент\s+/i,'');};
  const count = (n,one,few,many) => n+' '+(n%10===1&&n%100!==11?one:n%10>1&&n%10<5&&(n%100<12||n%100>14)?few:many);
  const $ = id => document.getElementById(id);
  const el = (tag,attrs={},...children) => {
    const n=document.createElement(tag);
    Object.entries(attrs).forEach(([k,v])=>{if(v!==undefined&&v!==null)n.setAttribute(k,String(v));});
    for(const c of children.flat()) if(c!==null&&c!==undefined)n.append(c instanceof Node?c:document.createTextNode(String(c)));
    return n;
  };
  const button=(label,fn,attrs={})=>{const n=el('button',{type:'button',class:'secondary small',...attrs},label);n.addEventListener('click',fn);return n;};
  const field=(label,control)=>el('label',{class:'fb-field'},el('span',{},label),control);
  const options=(values,first)=>[...(first?[el('option',{value:''},first)]:[]),...Object.entries(values).map(([v,l])=>el('option',{value:v},l))];
  const key=()=>Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('');
  const stamp=t=>window.BBWords.when(t);
  let api, scopes=[], filterScope='all', desiredScope=null, desiredContext=null, unsentContext=null, offset=0, generation=0, detailGeneration=0, selected=null, requestDrafts=new Map();
  let recurrenceOffset=0, recurrenceScope=null, recurrenceGeneration=0;
  const RECEIPTS='bb_feedback_receipts_v1';
  try {
    const saved=JSON.parse(localStorage.getItem(RECEIPTS)||'[]');
    if(Array.isArray(saved)) requestDrafts=new Map(saved.slice(-100));
  }catch(e){ /* storage disabled; keep receipts in this page */ }
  function persistReceipts(){
    try{localStorage.setItem(RECEIPTS,JSON.stringify(Array.from(requestDrafts).slice(-100)));}catch(e){ /* no localStorage */ }
  }
  // What is typed and not sent yet, by the form it stands in: a card drawn anew (another complaint, the next page, an
  // answer that came for its neighbour) gives it back. It goes when it is sent.
  const drafts=new Map();
  const spot=n=>n.id||n.dataset.draftId||'';
  const drafted=n=>drafts.get(n.closest('[data-draft]')?.dataset.draft);
  function keep(host,name){
    host.dataset.draft=name;
    if(!host.dataset.keeps){
      host.dataset.keeps='1';
      const save=e=>{
        const n=e.target;if(!spot(n))return;
        const now=host.dataset.draft;if(!drafts.has(now))drafts.set(now,{});
        drafts.get(now)[spot(n)]=n.type==='checkbox'?n.checked:n.value;
      };
      host.addEventListener('input',save);host.addEventListener('change',save);
    }
    for(const n of host.querySelectorAll('input,textarea,select'))give(n);
  }
  /** Puts back what was typed here; for a list that is read later — once it is read. */
  function give(n){
    const had=drafted(n),was=had?.[spot(n)];
    if(was===undefined)return;
    if(n.type==='checkbox')n.checked=was;else n.value=was;
    for(let box=n.closest('details');box;box=box.parentElement?.closest('details'))box.open=true;
    n.dispatchEvent(new Event('change'));
  }
  function forget(form){
    const had=form&&drafted(form);
    if(had)for(const n of form.querySelectorAll('input,textarea,select'))delete had[spot(n)];
  }
  const localOnly=()=>document.documentElement.dataset.publicGateway!=='true'&&document.documentElement.dataset.mobileDevice!=='true';
  const error=(host,e)=>{host.textContent=e.message||String(e);};
  async function write(url,scope,payload,slot,form) {
    // The same text sent again goes under the same key: when the answer was lost, the server gives it once more and
    // writes nothing twice.
    slot=scope+':'+slot;
    const bytes=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(JSON.stringify({scope,payload})));
    const signature=Array.from(new Uint8Array(bytes),b=>b.toString(16).padStart(2,'0')).join('');
    let prior=requestDrafts.get(slot);
    if(prior&&prior.signature!==signature) {
      // Another text after a lost answer. A decision names the version of the complaint it is about, so the server itself
      // refuses a second one; a message has no such guard, and the person looks at the list first. Once.
      if(prior.uncertain&&!('expected_revision' in payload)&&!prior.warned) {
        prior.warned=true;persistReceipts();loadList();
        throw new Error('Ответ на прошлую отправку не дошёл: она могла записаться. Посмотрите в списке. Если записи нет, отправьте ещё раз.');
      }
      prior=null;
    }
    const draft=prior||{signature,key:key(),uncertain:true};
    draft.uncertain=true;requestDrafts.set(slot,draft);persistReceipts();
    try {
      const result=await api(url,{method:'POST',body:JSON.stringify({scope,key:draft.key,payload})});
      requestDrafts.delete(slot);persistReceipts();forget(form);
      return result;
    } catch(e) {
      draft.uncertain=!e.status||e.status>=500;
      if(!draft.uncertain)requestDrafts.delete(slot);
      persistReceipts();throw e;
    }
  }

  function scopeOptions(includeAll) {
    const out=includeAll?[el('option',{value:'all'},'Везде')]:[];
    for(const s of scopes) {
      const opt=el('option',{value:s.key},s.name+(s.available?'':' — недоступно'));
      opt.disabled=!s.available;
      out.push(opt);
    }
    return out;
  }

  async function render(fn) {
    api=fn;
    const host=$('feedback-body');
    if(!host)return;
    const token=++generation;++detailGeneration;++recurrenceGeneration;recurrenceOffset=0;recurrenceScope=null;
    if(!localOnly()){host.replaceChildren(el('p',{class:'cx-muted'},'Курилка открывается только в Студии на вашем компьютере: в ней бывают подробности работы, которые наружу не отдаются.'));return;}
    host.replaceChildren(el('p',{class:'cx-muted'},'Читаю жалобы…'));
    try {
      const data=await api('/api/feedback/scopes');
      if(token!==generation)return;
      scopes=data.scopes;
      if(desiredScope){filterScope=desiredScope;desiredScope=null;}
      if(filterScope!=='all'&&!scopes.some(s=>s.key===filterScope&&s.available))filterScope='all';
      offset=0;selected=null;
      const scope=el('select',{id:'fb-scope'},scopeOptions(true));scope.value=filterScope;
      const status=el('select',{id:'fb-status'},options(STATUS,'Все'));
      const category=el('select',{id:'fb-category'},options(CATEGORIES,'Обо всём'));
      const query=el('input',{id:'fb-query',type:'search',placeholder:'Слова из заголовка'});
      const component=el('input',{id:'fb-component',type:'text'});
      const version=el('input',{id:'fb-version',type:'text'});
      const actor=el('input',{id:'fb-actor',type:'text',placeholder:'имя агента или «я»'});
      const confidence=el('select',{id:'fb-confidence'},options({unknown:'Не проверяли',observed:'Видели, но не повторяли',reproduced:'Удалось повторить'},'Не важно'));
      const since=el('input',{id:'fb-since',type:'date'}),until=el('input',{id:'fb-until',type:'date'});
      const advanced=el('details',{},el('summary',{},'Ещё условия'),el('div',{class:'fb-filters'},field('Что мешало',component),field('Версия',version),field('Кто сообщил',actor),field('Удалось ли повторить',confidence),field('С даты',since),field('До даты',until)));
      const filters=el('div',{},el('div',{class:'fb-filters'},field('Где',scope),field('Что с жалобой',status),field('О чём',category),field('Найти',query),
        el('div',{class:'fb-row'},button('Обновить',()=>{offset=0;loadList();}),button('Сбросить',()=>{scope.value='all';for(const ctrl of [status,category,query,component,version,actor,confidence,since,until])ctrl.value='';filterScope='all';offset=0;loadList();}))),advanced);
      for(const ctrl of [scope,status,category])ctrl.addEventListener('change',()=>{
        filterScope=scope.value;offset=0;
        if(ctrl===scope){if(scope.value!=='all')$('fb-create-scope').value=scope.value;++detailGeneration;selected=null;$('fb-detail').replaceChildren(el('p',{class:'cx-muted'},'Выберите жалобу.'));}
        loadList();
      });
      for(const ctrl of [query,component,version,actor,confidence,since,until])ctrl.addEventListener('change',()=>{offset=0;loadList();});
      host.replaceChildren(filters,el('div',{id:'fb-summary',class:'fb-summary'}),createForm(),el('div',{class:'fb-columns'},
        el('div',{id:'fb-list',class:'fb-list','aria-label':'Жалобы'}),el('article',{id:'fb-detail',class:'fb-detail'},el('p',{class:'cx-muted'},'Выберите жалобу, чтобы увидеть, что случилось, и решить, что с ней делать.'))),recurrencesPanel());
      await loadList();
    } catch(e) {if(token===generation)error(host,e);}
  }

  function createForm() {
    const scope=el('select',{id:'fb-create-scope'},scopeOptions(false));scope.value=filterScope==='all'?'studio':filterScope;
    const category=el('select',{id:'fb-create-category'},options(CATEGORIES));
    const title=el('input',{id:'fb-create-title',maxlength:200,required:'required'});
    const actual=el('textarea',{id:'fb-create-actual',rows:3,maxlength:4000,required:'required'});
    const expected=el('textarea',{id:'fb-create-expected',rows:2,maxlength:4000});
    const steps=el('textarea',{id:'fb-create-steps',rows:2,maxlength:4000});
    const component=el('input',{id:'fb-create-component',maxlength:120});
    const version=el('input',{id:'fb-create-version',maxlength:120});
    const impact=el('select',{id:'fb-create-impact'},options(IMPACT));
    const context=el('input',{id:'fb-create-context',maxlength:120,placeholder:'код задачи'});
    const run=el('input',{id:'fb-create-run',maxlength:120});
    const job=el('input',{id:'fb-create-job',maxlength:120});
    const operation=el('input',{id:'fb-create-operation',maxlength:120});
    const refs=el('input',{id:'fb-create-refs',maxlength:800,placeholder:'коды через пробел: res:… или asset:…'});
    const from=desiredContext||(unsentContext&&drafts.get(unsentContext.name)?unsentContext.context:null);
    const name='report'+(from?':'+JSON.stringify(from):'');
    if(from)unsentContext={name,context:from};
    if(from){
      const value=(k,n)=>typeof from[k]==='string'?from[k].slice(0,n):'';
      context.value=value('task_id',120);run.value=value('run_id',120);
      job.value=value('job_id',120);operation.value=value('operation_id',120);
      title.value=value('title',200);actual.value=value('actual',4000);
      component.value=value('component_id',120);
      if(Object.hasOwn(CATEGORIES,from.category))category.value=from.category;
    }
    const notice=el('p',{id:'fb-create-notice',role:'status',class:'fb-notice'});
    const submit=el('button',{type:'submit',id:'fb-create-submit',class:'primary'},'Отправить');
    const details=el('details',{},el('summary',{},'Подробности, если знаете'),el('div',{class:'fb-form-grid'},
      field('Как должно быть',expected),field('Как повторить',steps),field('Что мешало (инструмент, экран)',component),field('Версия',version),field('Насколько мешает',impact),field('В какой задаче',context),field('Код запуска агента',run),field('Код задания инструмента',job),field('Команда инструмента',operation),field('Файлы проекта',refs)));
    details.open=!!from;desiredContext=null;
    const form=el('form',{id:'fb-create',class:'fb-create'},
      el('p',{class:'cx-muted'},'Работа от этого не начнётся и список задач не изменится: это запись, к которой можно вернуться. Пароли и ключи сюда не вставляйте.'),
      el('div',{class:'fb-form-grid'},field('Где',scope),field('О чём',category),field('Заголовок',title),field('Что случилось',actual)),details,submit,notice);
    const report=el('details',{id:'fb-report',class:'fb-report'},el('summary',{},'Сообщить о помехе'),form);
    report.open=details.open;
    form.addEventListener('submit',async e=>{
      e.preventDefault();submit.disabled=true;notice.textContent='Сохраняю…';
      const payload={category:category.value,title:title.value,actual:actual.value,impact:impact.value};
      for(const [k,v] of [['expected',expected],['steps',steps],['component_id',component],['version',version],['task_id',context],['run_id',run],['job_id',job],['operation_id',operation]])if(v.value.trim())payload[k]=v.value;
      if(refs.value.trim())payload.evidence_refs=refs.value.trim().split(/\s+/);
      try{
        const result=await write('/api/feedback/observations',scope.value,payload,'report',form);
        notice.textContent='Записано';notice.title='Код сообщения: '+result.observation_id;
        for(const n of [title,actual,expected,steps,component,version,context,run,job,operation,refs])n.value='';
        filterScope=scope.value;$('fb-scope').value=filterScope;offset=0;
        await loadList();await openIssue(filterScope,result.issue_id);
      }catch(err){error(notice,err);}finally{submit.disabled=false;}
    });
    keep(report,name);
    return report;
  }

  function recurrencesPanel(){
    const body=el('div',{id:'fb-recurrence-body'},el('p',{class:'cx-muted'},'Читаю…'));
    const panel=el('details',{id:'fb-recurrences',class:'fb-proposal'},el('summary',{},'Что повторяется'),el('p',{class:'cx-muted'},
      'Одинаковые сообщения, собранные вместе. Причина у них может быть разной, это ещё нужно проверить.'),body);
    panel.addEventListener('toggle',()=>{if(panel.open)loadRecurrences();else ++recurrenceGeneration;});
    return panel;
  }
  async function loadRecurrences(){
    const panel=$('fb-recurrences'),host=$('fb-recurrence-body');
    if(!panel?.open||!host)return;
    const sc=$('fb-scope').value;
    if(sc!==recurrenceScope){recurrenceScope=sc;recurrenceOffset=0;}
    const token=++recurrenceGeneration;
    host.replaceChildren(el('p',{class:'cx-muted'},'Читаю…'));
    try{
      const data=await api('/api/feedback/recurrences?'+new URLSearchParams({scope:sc,limit:'20',offset:String(recurrenceOffset)}));
      if(token!==recurrenceGeneration||!panel.open)return;
      const cards=data.groups.map(g=>{
        const place=[(g.scope_name||(scopes.find(s=>s.key===g.scope_key)||{}).name||g.scope_key),g.component_id,g.version?'версия '+g.version:null].filter(Boolean).join(', ');
        const resolved=g.last_resolution;
        return el('section',{class:'fb-rec-card'},el('strong',{},g.title),
          el('p',{class:'cx-muted'},place),
          el('p',{},'Сообщений: '+g.observation_count+', от разных авторов: '+g.actor_count+', жалоб: '+g.issue_count+(g.open_issue_count?', из них не закрыто: '+g.open_issue_count:'')),
          el('p',{class:'cx-muted'},(g.reproduced_count?'Удалось повторить: '+g.reproduced_count+'. ':'')+'Впервые '+stamp(g.first_seen)+', последний раз '+stamp(g.last_seen)+'.'),
          el('details',{},el('summary',{},'Подробнее'),
            el('p',{class:'cx-muted'},'Со связанной задачей: '+g.linked_issue_count+', закрыто: '+g.closed_issue_count+', отложено: '+g.deferred_issue_count+(g.duplicate_issue_count?', объединено: '+g.duplicate_issue_count:'')+'.'),
            el('p',{class:'cx-muted'},'Встретилось в задачах: '+g.task_count+', в запусках агентов: '+g.run_count+', в заданиях инструментов: '+g.job_count+'. Сообщений, где это указано: '+g.task_context_observations+', '+g.run_context_observations+' и '+g.job_context_observations+'.'),
            el('p',{class:'cx-muted'},'Видели, но не повторяли: '+g.observed_count+', не указано: '+g.unknown_confidence_count+'.'),
            g.adapter_version||g.harness_version?el('p',{class:'cx-muted'},[g.adapter_version?'Версия подключения: '+g.adapter_version:null,g.harness_version?'программа агента: '+g.harness_version:null].filter(Boolean).join(', ')):null),
          resolved?el('div',{class:'fb-fact'},el('strong',{},'Одну из жалоб вы закрыли '),stamp(resolved.resolved_at)+(resolved.solution_version?', версия '+resolved.solution_version:'')+'. ',button('Открыть её',()=>openIssue(g.scope_key,resolved.resolved_issue_id))):null,
          g.after_resolution_reports?el('div',{class:'fb-fact'},el('strong',{},'После этого пришло ещё: '),g.after_resolution_reports+'. ',
            g.after_resolution_reproduced?'Похоже, помеха вернулась: её удалось повторить '+stamp(g.latest_after_resolution_reproduced_at)+'.':'Повторить помеху никто не пробовал.') : null,
          el('div',{class:'fb-row'},el('span',{class:'cx-muted'},g.issue_ids.length<g.issue_count?'Жалобы ('+g.issue_ids.length+' из '+g.issue_count+'):':'Жалобы:'),...(g.issue_refs||g.issue_ids.map(id=>({issue_id:id}))).map((r,i)=>button((r.status?(STATUS[r.status]||r.status):'Открыть')+(g.issue_ids.length>1?', '+(i+1):''),()=>openIssue(g.scope_key,r.issue_id),{title:r.issue_id}))));
      });
      const more=recurrenceOffset+20<data.total;
      host.replaceChildren(...[el('div',{class:'fb-row'},el('strong',{},data.total?'Повторов: '+data.total:'Повторов пока нет'),button('Обновить',loadRecurrences)),
        data.unavailable_scopes.length?el('p',{class:'fb-notice'},'Проектов сейчас не прочитать: '+data.unavailable_scopes.length+'. Здесь видно не всё.'):null,
        ...cards,el('div',{class:'fb-row'},recurrenceOffset?button('Назад',()=>{recurrenceOffset=Math.max(0,recurrenceOffset-20);loadRecurrences();}):null,
          more?(sc==='all'&&recurrenceOffset+20>1000?el('span',{class:'cx-muted'},'Дальше — только по одному проекту: выберите его вверху.'):button('Дальше',()=>{recurrenceOffset+=20;loadRecurrences();})):null)].filter(Boolean));
    }catch(e){if(token===recurrenceGeneration)error(host,e);}
  }

  async function loadList() {
    const host=$('fb-list');if(!host)return;
    const token=++generation;
    const params=new URLSearchParams({scope:$('fb-scope').value,limit:'40',offset:String(offset)});
    for(const id of ['status','category','query','component','version','actor','confidence','since','until'])if($('fb-'+id).value)params.set(id,id==='actor'?actorOf($('fb-actor').value):$('fb-'+id).value);
    host.replaceChildren(el('p',{class:'cx-muted'},'Читаю…'));
    try {
      const data=await api('/api/feedback/issues?'+params);
      if(token!==generation)return;
      $('fb-summary').replaceChildren(...[el('strong',{},'Жалоб: '+(data.total-(data.counts.DUPLICATE||0))),
        el('span',{},'Сообщений: '+data.observations),
        ...Object.entries(data.counts).map(([k,v])=>el('span',{class:'fb-chip'},(STATUS[k]||k)+': '+v)),
        data.unavailable_scopes.length?el('span',{class:'fb-notice'},'Проектов сейчас не прочитать: '+data.unavailable_scopes.length+'. Здесь видно не всё.'):null].filter(Boolean));
      const cards=data.issues.map(r=>{
        const scopeName=(scopes.find(s=>s.key===r.scope_key)||{}).name||r.scope_key;
        const card=el('button',{type:'button',class:'fb-card'+(selected?.id===r.id?' fb-selected':''),'data-issue':r.id,'data-status':r.status},
          el('strong',{},r.title),el('span',{class:'fb-chip'},STATUS[r.status]||r.status),
          el('span',{class:'cx-muted'},scopeName+', '+(CATEGORIES[r.category]||r.category).toLowerCase()+', '+count(r.observation_count||0,'сообщение','сообщения','сообщений')),
          el('span',{class:'cx-muted'},[r.component_id,r.version?'версия '+r.version:null,r.impact&&r.impact!=='unknown'?IMPACT[r.impact].toLowerCase():null,stamp(r.last_seen)].filter(Boolean).join(', ')),r.linked_task_id&&r.status!=='LINKED'?el('span',{class:'cx-muted',title:'Код задачи: '+r.linked_task_id},'Есть задача'):null);
        card.addEventListener('click',()=>openIssue(r.scope_key,r.id));return card;
      });
      const pager=el('div',{class:'fb-row'},offset?button('Назад',()=>{offset=Math.max(0,offset-40);loadList();}):null,
        el('span',{class:'cx-muted'},data.total?String(offset+1)+'–'+Math.min(offset+40,data.total)+' из '+data.total:(filterScope==='all'&&!['status','category','query','component','version','actor','confidence','since','until'].some(id=>$('fb-'+id).value)?'Жалоб пока нет. Агенты пишут сюда, когда им что-то мешает; вы можете написать сами.':'Здесь жалоб нет.')),
        offset+40<data.total?($('fb-scope').value==='all'&&offset+40>1000?el('span',{class:'cx-muted'},'Дальше — только по одному проекту: выберите его вверху.'):button('Дальше',()=>{offset+=40;loadList();})):null);
      host.replaceChildren(...cards,pager);
      if($('fb-recurrences')?.open)loadRecurrences();
    }catch(e){if(token===generation)error(host,e);}
  }

  async function openIssue(scope,id,page={}) {
    const host=$('fb-detail');if(!host)return;
    const token=++detailGeneration;selected={scope,id};
    host.replaceChildren(el('p',{class:'cx-muted'},'Читаю жалобу…'));
    try {
      const row=await api('/api/feedback/issues/'+encodeURIComponent(id)+'?'+new URLSearchParams({scope,...page}));
      if(token!==detailGeneration)return;
      drawDetail(host,scope,row);
      document.querySelectorAll('.fb-card').forEach(n=>n.classList.toggle('fb-selected',n.dataset.issue===id));
    }catch(e){if(token===detailGeneration)error(host,e);}
  }

  function textRow(label,value) {return value?el('div',{class:'fb-fact'},el('strong',{},label+': '),String(value)):null;}
  function download(row,markdown){
    const text=markdown?['# '+row.title,'Состояние: '+(STATUS[row.status]||row.status),'Код: '+row.id,
      ...row.observations.flatMap(o=>['','## '+o.title,who(o.actor_id)+', '+stamp(o.created_at),o.actual,'Как должно быть: '+(o.expected||'не указано'),
        ...o.clarifications.map(c=>'Уточнение ('+who(c.actor_id)+'): '+c.text)]),
      ...(row.verification?['','## Проверка',row.verification.version,row.verification.before,row.verification.after]:[]),
      ...(row.resolution?['','## Решение',row.resolution.instruction]:[]),
      '','## Что было с жалобой',...row.history.map(h=>stamp(h.created_at)+': '+(DID[h.action]||h.action)+', '+who(h.actor_id)+(h.payload.reason?'. '+h.payload.reason:''))].join('\n'):JSON.stringify(row,null,2);
    const url=URL.createObjectURL(new Blob([text],{type:markdown?'text/markdown':'application/json'}));
    const a=el('a',{href:url,download:row.id+(markdown?'.md':'.json')});a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  function drawDetail(host,scope,row){
    const page=row.page;
    function pageBar(kind,total,label){
      const offset=page[kind+'_offset'],limit=page[kind+'_limit'];
      if(total<=limit&&!offset)return null;
      const changed=n=>openIssue(scope,row.id,{...page,[kind+'_offset']:Math.max(0,n)});
      return el('div',{class:'fb-row'},offset?button('Назад',()=>changed(offset-limit)):null,
        el('span',{class:'cx-muted'},label+': '+(offset+1)+'–'+Math.min(offset+limit,total)+' из '+total),
        offset+limit<total?button('Дальше',()=>changed(offset+limit)):null);
    }
    const notice=el('p',{class:'fb-notice',role:'status'});
    const observations=row.observations.map(o=>{
      const check=el('input',{type:'checkbox','data-observation':o.id,'data-draft-id':'split:'+o.id,class:'fb-split-check'});
      const text=el('textarea',{class:'fb-clarification-text',rows:2,maxlength:4000,placeholder:'Что добавить к этому сообщению','aria-label':'Уточнение к сообщению','data-draft-id':'clarify:'+o.id});
      const clarify=button('Добавить уточнение',async()=>{
        if(!text.value.trim())return;
        clarify.disabled=true;
        try{await write('/api/feedback/observations/'+encodeURIComponent(o.id)+'/clarifications',scope,{text:text.value},'clarify:'+o.id,text.parentElement);
          await loadList();await openIssue(scope,row.id);
        }catch(e){error(notice,e);}finally{clarify.disabled=false;}
      },{class:'secondary small fb-clarification-submit'});
      return el('section',{class:'fb-observation'},el('div',{class:'fb-row'},el('strong',{},o.title),el('label',{class:'fb-split-option',hidden:'hidden'},check,' в отдельную жалобу')),
        el('p',{class:'cx-muted',title:'Код сообщения: '+o.id},who(o.actor_id)+', '+stamp(o.created_at)),
        textRow('Что случилось',o.actual),textRow('Как должно быть',o.expected),textRow('Как повторить',o.steps),textRow('Что мешало',[o.component_id,o.version].filter(Boolean).join(', версия ')),
        textRow('Задача',o.task_id),textRow('Запуск агента',o.run_id),textRow('Задание инструмента',o.job_id),textRow('Как обошли',o.workaround),
        o.evidence_refs?.length?el('div',{class:'fb-row'},el('strong',{},'Файлы проекта: '),...o.evidence_refs.map(ref=>button(ref,async()=>{
          if(!scope.startsWith('project:'))return;
          const pid=scope.slice('project:'.length);
          try{
            const card=await api('/api/connected/'+encodeURIComponent(pid)+'/workspace/resources/'+encodeURIComponent(ref));
            const r=card.resource;
            if(!r||!['product','companion','assets'].includes(r.source_id))throw new Error('Этого файла в проекте больше нет');
            if(r.viewable&&window.BBViewer)window.BBViewer.open({projectId:pid,projectName:(scopes.find(s=>s.key===scope)||{}).name,root:r.viewer_root,path:r.viewer_path});
            else notice.textContent=r.name+(r.rel_path?', '+r.rel_path:'');
          }catch(e){error(notice,e);}
        }))):null,
        ...o.clarifications.map(c=>el('div',{class:'fb-clarification'},el('strong',{},who(c.actor_id)+', '+stamp(c.created_at)),el('p',{},c.text))),
        pageBar('clarification',o.clarification_total,'Уточнения'),
        text,clarify);
    });
    host.replaceChildren(...[el('h3',{},row.title),el('div',{class:'fb-row'},el('span',{class:'fb-chip'},STATUS[row.status]||row.status)),
      el('p',{class:'cx-muted'},'Это слова тех, кому помеха встретилась. Причину ещё нужно проверить. Список задач меняется только по вашему решению.'),
      row.duplicate_of?button('Открыть жалобу, с которой объединили',()=>openIssue(scope,row.duplicate_of)):null,
      el('h4',{},'Сообщения ('+row.observation_total+')'),...observations,pageBar('observation',row.observation_total,'Сообщения'),
      row.similar_issue_ids.length?el('div',{class:'fb-candidates'},el('strong',{},'Похоже на другие жалобы: '),...row.similar_issue_ids.map((id,i)=>button('Открыть '+(i+1),()=>openIssue(scope,id),{title:id}))):null,
      showProposal(scope,row,notice),
      ['DUPLICATE','DEFERRED','REJECTED','EXTERNAL'].includes(row.status)||row.task_link||row.pending_creation?null:proposalForm(scope,row,notice),
      row.status==='DUPLICATE'?null:taskControls(scope,row,notice),
      row.status==='DUPLICATE'||row.task_link||row.pending_creation?null:decisionForm(scope,row,notice),notice,
      el('h4',{},'Что с ней было ('+row.history_total+')'),...row.history.map(h=>el('div',{class:'fb-history'},el('strong',{},(DID[h.action]||h.action)+', '+who(h.actor_id)),el('span',{class:'cx-muted'},stamp(h.created_at)),h.payload.reason?el('p',{},h.payload.reason):null,h.related_issue_id?button('Открыть связанную',()=>openIssue(scope,h.related_issue_id),{title:h.related_issue_id}):null)),pageBar('history',row.history_total,'История'),
      el('div',{class:'fb-row fb-save'},el('span',{class:'cx-muted'},'Код жалобы: '+row.id),button('Скачать текстом',()=>download(row,true)),button('Скачать все данные',()=>download(row,false)))].filter(Boolean));
    keep(host,scope+':'+row.id);
  }


  function evaluationSummary(plan){
    if(!plan)return null;
    return el('section',{class:'fb-fact fb-evaluation-summary'},el('h4',{},'Как проверим, что помеха ушла'),
      textRow('Случай',plan.case_id),textRow('Условия',plan.conditions+' (код '+plan.conditions_id+')'),
      textRow('Проверка до исправления',plan.baseline_ref),
      textRow('Могла ли помеха проявиться до исправления',EXPOSURES[plan.baseline_exposure]||plan.baseline_exposure),
      textRow('Как было до исправления',BASELINE_SIGNALS[plan.baseline_signal]||plan.baseline_signal),
      textRow('На что смотрим',plan.measure),textRow('Когда считаем исправленным',SUCCESS_TARGETS[plan.success_target]||plan.success_target),
      textRow('Что не должно сломаться',plan.guard_success_criterion),
      el('p',{class:'cx-muted'},'Сравниваем один и тот же случай до и после. Если помеха и не могла проявиться, это не успех.'));
  }
  function proposalForm(scope,row,notice){
    const inputs={};
    const details=el('details',{id:'fb-proposal-form',class:'fb-proposal'},el('summary',{},'Предложить исправление'));
    const controls=[
      ['confirmed_facts','facts','Что известно точно'],['hypotheses','hypotheses','Догадки'],
      ['proposed_change','change','Что изменить'],['write_scope','scope','Что при этом можно менять'],
      ['acceptance_criteria','criteria','Как понять, что исправлено'],['alternatives','alternatives','Другие способы'],
      ['risks','risks','Что может пойти не так'],['estimated_effort','effort','Сколько работы']
    ];
    const reproduction=el('select',{id:'fb-propose-reproduction'},options(REPRODUCTIONS));
    const targetKind=el('select',{id:'fb-propose-target-kind'},options(TARGET_KINDS,'Не указано'));
    const targetRef=el('input',{id:'fb-propose-target-reference',maxlength:240,placeholder:'название или путь одной строкой'});
    const confidence=el('select',{id:'fb-propose-evidence-confidence'},options(CONFIDENCES));

    const source=el('fieldset',{},el('legend',{},'На каких сообщениях основано'),...row.observations.map(o=>{
      const c=el('input',{type:'checkbox','data-proposal-source':o.id,'data-draft-id':'source:'+o.id});c.checked=true;return el('label',{class:'fb-row'},c,o.title+' ('+who(o.actor_id)+', '+stamp(o.created_at)+')');
    }));
    const enablePlan=el('input',{id:'fb-evaluation-enable',type:'checkbox'});
    const planInputs={
      case_id:el('input',{id:'fb-evaluation-case',maxlength:120}),
      conditions_id:el('input',{id:'fb-evaluation-conditions-id',maxlength:120}),
      conditions:el('textarea',{id:'fb-evaluation-conditions',rows:2,maxlength:2000}),
      baseline_observation_id:el('select',{id:'fb-evaluation-baseline-observation'},...row.observations.map(o=>el('option',{value:o.id},o.title+' ('+who(o.actor_id)+', '+stamp(o.created_at)+')'))),
      baseline_ref:el('input',{id:'fb-evaluation-baseline-ref',maxlength:240}),
      baseline_exposure:el('select',{id:'fb-evaluation-baseline-exposure'},options(EXPOSURES)),
      baseline_signal:el('select',{id:'fb-evaluation-baseline-signal'},options(BASELINE_SIGNALS)),
      measure:el('textarea',{id:'fb-evaluation-measure',rows:2,maxlength:1000}),
      success_target:el('select',{id:'fb-evaluation-success-target'},options(SUCCESS_TARGETS)),
      guard_success_criterion:el('textarea',{id:'fb-evaluation-guard',rows:2,maxlength:1000})
    };
    const planFields=el('div',{hidden:'hidden',class:'fb-decision'},el('p',{class:'cx-muted'},'Это план, сам он ничего не запускает. Если вы его одобрите, закрыть жалобу можно будет только после проверки того же случая уже с исправлением.'),
      ...[['case_id','Какой случай проверяем (короткое имя)'],['conditions_id','Имя для этих условий'],['conditions','При каких условиях'],['baseline_observation_id','Сообщение, где помеха видна'],['baseline_ref','Проверка до исправления (код или ссылка)'],['baseline_exposure','Помеха могла проявиться?'],['baseline_signal','Как было'],['measure','На что смотрим'],['success_target','Когда считаем исправленным'],['guard_success_criterion','Что не должно сломаться']].map(([k,l])=>field(l,planInputs[k])));
    enablePlan.addEventListener('change',()=>{planFields.hidden=!enablePlan.checked;});
    const planForm=el('section',{class:'fb-proposal'},el('label',{class:'fb-row'},enablePlan,'Записать, как проверим исправление'),planFields);

    const submit=el('button',{type:'submit',id:'fb-propose-submit',class:'primary'},'Сохранить предложение');
    const form=el('form',{class:'fb-decision'},el('p',{class:'cx-muted'},'Предложение ничего не меняет, пока вы его не одобрите.'),source,field('Что исправляем',targetKind),field('Что именно',targetRef),field('На чём основано',confidence),field('Удалось ли повторить',reproduction),
      ...controls.map(([k,id,label])=>field(label,inputs[k]=el('textarea',{id:'fb-propose-'+id,rows:2,maxlength:4000,required:['proposed_change','write_scope','acceptance_criteria'].includes(k)?'required':undefined}))),planForm,submit);
    form.addEventListener('submit',async e=>{
      e.preventDefault();submit.disabled=true;
      const payload={expected_revision:row.revision,reproduction:reproduction.value,
        source_observation_ids:Array.from(source.querySelectorAll('input:checked'),n=>n.dataset.proposalSource)};
      for(const [k,n] of Object.entries(inputs))if(n.value.trim())payload[k]=n.value;
      if(targetKind.value||targetRef.value.trim()){
        if(!targetKind.value||!targetRef.value.trim()){notice.textContent='Заполните «Что исправляем» и «Что именно» или оставьте оба поля пустыми.';submit.disabled=false;return;}
        payload.correction_target={kind:targetKind.value,reference:targetRef.value};
      }
      payload.evidence_confidence=confidence.value;
      if(enablePlan.checked){
        const plan=Object.fromEntries(Object.entries(planInputs).map(([k,v])=>[k,v.value]));
        if(Object.values(plan).some(v=>!v.trim())||!payload.source_observation_ids.includes(plan.baseline_observation_id)){
          notice.textContent='Заполните план целиком и отметьте выше сообщение, на которое он опирается.';submit.disabled=false;return;
        }
        payload.evaluation_plan=plan;
      }
      try{await write('/api/feedback/issues/'+encodeURIComponent(row.id)+'/analyses',scope,payload,'proposal:'+row.id,form);
        await loadList();await openIssue(scope,row.id);
      }catch(e){error(notice,e);}finally{submit.disabled=false;}
    });
    details.append(form);return details;
  }
  /** The approval stands for the version it was given to; making a task out of it does not take it back. */
  function approvalWords(row,p){
    const a=row.approval;
    if(a.proposal_id!==p.id)return p.id===row.latest_proposal.id?'одобрена прежняя версия, с тех пор предложение изменилось':'одобрена другая версия';
    return a.current||row.task_link||row.pending_creation?'одобрено':'было одобрено, но с тех пор с жалобой что-то решили: одобрите ещё раз';
  }
  function showProposal(scope,row,notice){
    const p=row.selected_proposal||row.latest_proposal;if(!p)return null;
    const historical=p.id!==row.latest_proposal.id;
    const pages=row.page;
    const content=el('section',{class:'fb-proposal',id:'fb-proposal-current'},el('h4',{},'Предложение'+(row.proposal_total>1?', версия '+p.revision:'')),
      el('p',{class:'cx-muted',title:'Код предложения: '+p.id},who(p.actor_id)+', '+stamp(p.created_at)),
      historical?button('К последней версии',()=>openIssue(scope,row.id)):null,
      p.correction_target?textRow('Что исправляем',(TARGET_KINDS[p.correction_target.kind]||p.correction_target.kind)+': '+p.correction_target.reference):null,
      textRow('На чём основано',CONFIDENCES[p.evidence_confidence||'unknown']),
      evaluationSummary(p.evaluation_plan),
      ...[['confirmed_facts','Что известно точно'],['hypotheses','Догадки'],['reproduction','Удалось ли повторить'],['proposed_change','Что изменить'],['write_scope','Что при этом можно менять'],['acceptance_criteria','Как понять, что исправлено'],['alternatives','Другие способы'],['risks','Что может пойти не так'],['estimated_effort','Сколько работы']].map(([k,l])=>textRow(l,k==='reproduction'?REPRODUCTIONS[p[k]]||p[k]:p[k])),
      row.approval?textRow('Ваше решение',approvalWords(row,p)):null,
      row.proposal_total>1?el('details',{},el('summary',{},'Версии ('+row.proposal_total+')'),...row.proposal_history.map(v=>button('Версия '+v.revision+', '+who(v.actor_id),()=>openIssue(scope,row.id,{...pages,proposal_id:v.id}))),
        pages.proposal_offset?button('Назад',()=>openIssue(scope,row.id,{...pages,proposal_offset:Math.max(0,pages.proposal_offset-pages.proposal_limit)})):null,
        pages.proposal_offset+pages.proposal_limit<row.proposal_total?button('Далее',()=>openIssue(scope,row.id,{...pages,proposal_offset:pages.proposal_offset+pages.proposal_limit})):null):null);
    if(!historical&&!row.task_link&&!row.pending_creation&&row.status==='PROPOSED'&&p.issue_revision===row.revision){
      if(p.evaluation_plan&&(p.evaluation_plan.baseline_exposure!=='exercised'||p.evaluation_plan.baseline_signal!=='present'||!p.evaluation_plan.guard_success_criterion)){
        content.append(el('p',{class:'fb-notice'},'Одобрить пока нельзя. В плане проверки должно быть записано, что помеха была и что не должно сломаться. Сохраните предложение ещё раз с этими сведениями.'));
        return content;
      }
      const reason=el('textarea',{id:'fb-approve-reason',rows:2,maxlength:2000,required:'required'});
      const submit=el('button',{type:'submit',id:'fb-approve-submit',class:'primary'},'Одобрить предложение');
      const form=el('form',{class:'fb-decision'},field('Почему',reason),submit);
      form.addEventListener('submit',async e=>{
        e.preventDefault();submit.disabled=true;
        try{await write('/api/feedback/issues/'+encodeURIComponent(row.id)+'/decisions',scope,{action:'approve',expected_revision:row.revision,proposal_id:p.id,reason:reason.value},'approve:'+row.id,form);
          await loadList();await openIssue(scope,row.id);
        }catch(e){error(notice,e);}finally{submit.disabled=false;}
      });content.append(form);
    }
    return content;
  }
  function destinations(scope,createOnly=false){
    return scopes.filter(s=>s.available&&s.key.startsWith('project:')&&(scope==='studio'||scope===s.key)&&(!createOnly||s.supports_create));
  }
  function destinationControl(scope,createOnly,id){
    const choices=destinations(scope,createOnly);
    return el('select',{id},...choices.map(s=>el('option',{value:s.key},s.name)));
  }

  function resolutionControls(scope,row,notice){
    const proof=row.task_link.proof||{},v=row.verification,r=row.resolution,plan=row.evaluation_plan,attempt=row.comparison_attempt;
    const base='/api/feedback/issues/'+encodeURIComponent(row.id);
    const box=el('section',{class:'fb-proposal',id:'fb-task-link'},el('h4',{},'Задача'),
      textRow('Проект',(scopes.find(s=>s.key==='project:'+row.task_link.project_id)||{}).name||row.task_link.project_id),
      textRow('Состояние',TASK[row.task_link.status]||row.task_link.status),
      el('div',{class:'fb-row'},proof.kind!=='native'&&window.BBConnected?button('Открыть задачу',()=>window.BBConnected.openTask(row.task_link.project_id.replace(/^project:/,''),row.task_link.task_id)):null,
        el('span',{class:'cx-muted'},'Код задачи: '+row.task_link.task_id)),
      el('p',{class:'cx-muted'},proof.accepted?'Работу по задаче вы приняли. Осталось проверить, ушла ли помеха.':'Когда работа по задаче будет сделана и вы её примете, здесь можно будет проверить, ушла ли помеха.'));
    if(plan)box.append(evaluationSummary(plan));
    if(attempt){
      const c=attempt.comparison;
      box.append(el('section',{id:'fb-comparison-attempt',class:'fb-fact'},el('h4',{},'Сравнение до и после'+(attempt.current?'':' (прежнее)')),
        textRow('Что вышло',COMPARE_OUTCOMES[attempt.outcome]||attempt.outcome),textRow('Случай',c.case_id),
        textRow('Условия',CONDITIONS_MATCH[c.conditions_match]||c.conditions_match),textRow('Проверка до',c.baseline_ref),textRow('Проверка после',c.after_ref),
        textRow('Могла ли помеха проявиться',EXPOSURES[c.after_exposure]||c.after_exposure),textRow('Как стало',AFTER_SIGNALS[c.after_signal]||c.after_signal),
        textRow('Примечание',c.note),textRow('Что не должно было сломаться',c.guard_success_criterion),textRow('Что с остальным',GUARD_OUTCOMES[c.after_guard]||c.after_guard),
        textRow('Проверка остального',c.guard_ref),textRow('Пояснение',c.guard_note),
        el('p',{class:'cx-muted'},attempt.meets_declared_target?'По этой записи помеха ушла, как и было задумано.':'По этой записи нельзя сказать, что помеха ушла. Жалоба остаётся открытой: нужна ещё одна проверка.')));
    }
    if(v)box.append(el('section',{id:'fb-verification',class:'fb-fact'},el('h4',{},'Проверка исправления'+(v.current?'':' (прежняя)')),textRow('Версия',v.version),textRow('Как было',v.before),textRow('Как стало',v.after),textRow('Почему так решили',v.reason),textRow('Проверки',v.evidence_ids.join(', ')),textRow('Файлы',v.resource_versions.map(x=>x.id).join(', '))));
    if(r)box.append(el('section',{id:'fb-resolution',class:'fb-fact'},el('h4',{},r.current?'Чем закончилось':'Чем закончилось в прошлый раз'),textRow('Версия',r.version),textRow('Почему закрыта',r.reason),textRow('Что запомнить исполнителям',r.instruction)));
    const verifiedNow=v?.current&&row.status==='VERIFIED';
    if(proof.accepted&&['LINKED','REOPENED','VERIFIED'].includes(row.status)&&!verifiedNow){
      const version=el('input',{id:'fb-verify-version',maxlength:120,required:'required'});
      const before=el('textarea',{id:'fb-verify-before',rows:2,maxlength:4000,required:'required'});
      const after=el('textarea',{id:'fb-verify-after',rows:2,maxlength:4000,required:'required'});
      const why=el('textarea',{id:'fb-verify-reason',rows:2,maxlength:2000,required:'required'});
      const refs=el('input',{id:'fb-verify-refs',maxlength:1000,placeholder:'коды через пробел: res:…'});
      const ev=el('fieldset',{},el('legend',{},'Проверки из принятой работы'),
        ...(proof.evidence_ids||[]).map(id=>{const c=el('input',{type:'checkbox','data-proof-evidence':id});c.checked=true;return el('label',{class:'fb-row'},c,id);}));
      const compareInputs=plan?{
        conditions_match:el('select',{id:'fb-compare-conditions',},options(CONDITIONS_MATCH)),
        after_ref:el('input',{id:'fb-compare-after-ref',maxlength:240,placeholder:'код проверки из принятой работы',required:'required'}),
        after_exposure:el('select',{id:'fb-compare-exposure'},options(EXPOSURES)),
        after_signal:el('select',{id:'fb-compare-signal'},options(AFTER_SIGNALS)),
        note:el('textarea',{id:'fb-compare-note',rows:2,maxlength:2000}),
        after_guard:el('select',{id:'fb-compare-guard'},options(GUARD_OUTCOMES)),
        guard_ref:el('input',{id:'fb-compare-guard-ref',maxlength:240,placeholder:'код проверки из списка выше'}),
        guard_note:el('textarea',{id:'fb-compare-guard-note',rows:2,maxlength:2000,required:'required'})
      }:null;
      if(compareInputs){
        const fresh=(proof.evidence_ids||[]).find(id=>id!==plan.baseline_ref&&!(row.evaluation_used_after_refs||[]).includes(id));
        compareInputs.after_ref.value=fresh||'';compareInputs.guard_ref.value=fresh||'';
      }
      const compareForm=compareInputs?el('section',{class:'fb-proposal'},el('h4',{},'Сравнить до и после'),
        el('p',{class:'cx-muted'},'Нужна новая проверка, уже с исправлением. Прежняя не подойдёт.'),
        ...[['conditions_match','Условия те же?'],['after_ref','Проверка после исправления'],['after_exposure','Помеха могла проявиться?'],['after_signal','Как стало'],['note','Примечание'],['after_guard','Остальное работает?'],['guard_ref','Чем проверили остальное'],['guard_note','Что именно проверили']].map(([k,l])=>field(l,compareInputs[k]))):null;
      const submit=el('button',{type:'submit',id:'fb-verify-submit',class:'primary'},'Записать проверку');
      const f=el('form',{id:'fb-verify-form',class:'fb-decision'},el('h4',{},'Проверка исправления'),
        el('p',{class:'cx-muted'},proof.kind==='native'?'Проверяете вы сами: автоматических проверок у этой задачи нет.':'Отметьте проверки из принятой работы, на которые опираетесь.'),
        field('Какую версию проверили',version),field('Как было',before),field('Как стало',after),ev,
        proof.kind==='connected'?field('Файлы проекта, если нужны',refs):null,compareForm,field('Почему считаете так',why),submit);
      f.addEventListener('submit',async e=>{
        e.preventDefault();submit.disabled=true;
        const payload={expected_revision:row.revision,proof_token:proof.token,version:version.value,before:before.value,after:after.value,reason:why.value,
          evidence_ids:Array.from(ev.querySelectorAll('input:checked'),n=>n.dataset.proofEvidence),evidence_refs:refs.value.trim()?refs.value.trim().split(/\s+/):[]};
        if(compareInputs){
          payload.comparison={proposal_id:row.evaluation_proposal_id,case_id:plan.case_id,conditions_id:plan.conditions_id,baseline_ref:plan.baseline_ref,...Object.fromEntries(Object.entries(compareInputs).map(([k,v])=>[k,v.value]))};
        }
        try{await write(base+'/verify',scope,payload,'verify:'+row.id,f);await loadList();await openIssue(scope,row.id);}
        catch(e){error(notice,e);}finally{submit.disabled=false;}
      });box.append(f);
    }
    if(verifiedNow){
      const instruction=el('textarea',{id:'fb-resolve-instruction',rows:3,maxlength:4000,required:'required'}),why=el('textarea',{id:'fb-resolve-reason',rows:2,maxlength:2000,required:'required'});
      const submit=el('button',{type:'submit',id:'fb-resolve-submit',class:'primary'},'Закрыть жалобу');
      const f=el('form',{id:'fb-resolve-form',class:'fb-decision'},el('h4',{},'Закрыть жалобу'),field('Что запомнить исполнителям',instruction),field('Почему закрываем',why),submit);
      f.addEventListener('submit',async e=>{
        e.preventDefault();submit.disabled=true;
        try{await write(base+'/resolve',scope,{expected_revision:row.revision,proof_token:proof.token,verification_id:v.id,reason:why.value,instruction:instruction.value},'resolve:'+row.id,f);await loadList();await openIssue(scope,row.id);}
        catch(e){error(notice,e);}finally{submit.disabled=false;}
      });box.append(f);
    }
    if(['VERIFIED','RESOLVED'].includes(row.status)){
      const why=el('textarea',{id:'fb-reopen-reason',rows:2,maxlength:2000,required:'required'}),submit=el('button',{type:'submit',id:'fb-reopen-submit',class:'secondary'},'Открыть жалобу снова');
      const f=el('form',{class:'fb-decision'},field('Что случилось',why),submit);
      f.addEventListener('submit',async e=>{
        e.preventDefault();submit.disabled=true;
        try{await write(base+'/reopen',scope,{expected_revision:row.revision,reason:why.value},'reopen:'+row.id,f);await loadList();await openIssue(scope,row.id);}
        catch(e){error(notice,e);}finally{submit.disabled=false;}
      });box.append(f);
    }
    if(row.status==='REOPENED')box.append(el('p',{class:'cx-muted'},'Помеха вернулась. Нужна новая работа по задаче, которую вы примете, или отдельная жалоба с новой задачей.'));
    return box;
  }
  function taskControls(scope,row,notice){
    if(row.task_link)return resolutionControls(scope,row,notice);
    const base='/api/feedback/issues/'+encodeURIComponent(row.id);
    if(row.pending_creation){
      const p=row.pending_creation;
      const b=button('Закончить создание',async()=>{
        b.disabled=true;
        try{await api(base+'/create-task',{method:'POST',body:JSON.stringify({scope,key:p.key,payload:p.payload})});
          requestDrafts.delete(scope+':create:'+row.id);persistReceipts();await loadList();await openIssue(scope,row.id);
        }catch(e){error(notice,e);}finally{b.disabled=false;}
      });
      return el('section',{class:'fb-proposal'},el('h4',{},'Задача создаётся'),textRow('Проект',(scopes.find(s=>s.key===p.project_id||s.key==='project:'+p.project_id)||{}).name||p.project_id),textRow('Код задачи',p.task_id),el('p',{class:'cx-muted'},'Прошлый раз создание не закончилось. Нажмите, чтобы довести его до конца: второй задачи не появится.'),b);
    }
    if(!destinations(scope).length)return null;
    const target=destinationControl(scope,false,'fb-link-project'),task=el('select',{id:'fb-link-task'}),manual=el('input',{id:'fb-link-code',maxlength:100,placeholder:'код задачи'}),reason=el('textarea',{id:'fb-link-reason',rows:2,maxlength:2000,required:'required'});
    const status=el('p',{class:'cx-muted'}),submit=el('button',{type:'submit',id:'fb-link-submit',class:'primary'},'Уже есть такая задача');
    const link=el('details',{id:'fb-link-form',class:'fb-proposal'},el('summary',{},'Уже есть такая задача'));
    let loadToken=0;
    async function readTasks(){
      const token=++loadToken;task.replaceChildren(el('option',{value:''},'Читаю…'));
      try{
        const data=await api('/api/feedback/tasks?'+new URLSearchParams({scope:target.value}));
        if(token!==loadToken)return;
        task.replaceChildren(el('option',{value:''},'Выберите задачу'),...data.tasks.map(t=>el('option',{value:t.id},t.title.slice(0,120)+' ('+(TASK[t.status]||t.status)+', '+t.id+')')));give(task);
        status.textContent=data.tasks.length<data.total?'Показано '+data.tasks.length+' из '+data.total+'. Нет нужной — впишите её код.':'';
      }catch(e){if(token===loadToken)error(status,e);}
    }
    link.addEventListener('toggle',()=>{if(link.open)readTasks();});
    target.addEventListener('change',readTasks);
    const form=el('form',{class:'fb-decision'},field('Проект',target),field('Задача',task),field('Или её код',manual),status,field('Почему она об этом',reason),submit);
    form.addEventListener('submit',async e=>{
      e.preventDefault();submit.disabled=true;
      try{await write(base+'/link',scope,{expected_revision:row.revision,task_id:manual.value.trim()||task.value,target_project_id:target.value.slice(8),reason:reason.value},'link:'+row.id,form);
        await loadList();await openIssue(scope,row.id);
      }catch(e){error(notice,e);}finally{submit.disabled=false;}
    });link.append(form);
    const children=[link];
    if(row.approval?.current&&destinations(scope,true).length&&(!row.selected_proposal||row.selected_proposal.id===row.latest_proposal.id)){
      const dest=destinationControl(scope,true,'fb-create-task-project'),why=el('textarea',{id:'fb-create-task-reason',rows:2,maxlength:2000,required:'required'});
      const b=el('button',{type:'submit',id:'fb-create-task-submit',class:'primary'},'Создать задачу');
      const f=el('form',{class:'fb-decision fb-proposal'},el('h4',{},'Завести задачу'),el('p',{class:'cx-muted'},'Встанет в конец списка задач. То, что уже делается, и порядок задач не изменятся.'),field('Проект',dest),field('Почему нужна задача',why),b);
      f.addEventListener('submit',async e=>{
        e.preventDefault();b.disabled=true;
        try{await write(base+'/create-task',scope,{expected_revision:row.revision,proposal_id:row.latest_proposal.id,target_project_id:dest.value.slice(8),reason:why.value},'create:'+row.id,f);
          await loadList();await openIssue(scope,row.id);
        }catch(e){error(notice,e);}finally{b.disabled=false;}
      });children.push(f);
    }
    return el('div',{},children);
  }
  function decisionForm(scope,row,notice){
    const action=el('select',{id:'fb-decision-action'},options(ACTIONS,'Выберите действие'));
    const reason=el('textarea',{id:'fb-decision-reason',rows:2,maxlength:2000,required:'required'});
    const source=el('select',{id:'fb-merge-source'},el('option',{value:''},'Выберите другую жалобу'));
    const manual=el('input',{id:'fb-merge-code',maxlength:80,placeholder:'или её код','aria-label':'Код другой жалобы'});
    const sourceStatus=el('p',{class:'cx-muted'});
    let revisions=new Map(),mergeReady=false;
    const mergeBox=el('div',{class:'fb-merge',hidden:'hidden'},field('С какой жалобой',source),field('Или её код',manual),
      button('Найти по коду',async()=>{
        try{const item=await api('/api/feedback/issues/'+encodeURIComponent(manual.value.trim())+'?'+new URLSearchParams({scope}));
          if(item.id===row.id||item.status==='DUPLICATE')throw new Error('Выберите другую открытую жалобу');
          revisions.set(item.id,item.revision);
          if(!Array.from(source.options).some(o=>o.value===item.id))source.append(el('option',{value:item.id},item.title));
          source.value=item.id;sourceStatus.textContent=item.title+', '+count(item.observation_total??item.observations.length,'сообщение','сообщения','сообщений');
        }catch(e){error(sourceStatus,e);}
      }),sourceStatus);
    const submit=el('button',{type:'submit',id:'fb-decision-submit',class:'primary'},'Записать решение');
    const form=el('form',{class:'fb-decision'},el('h4',{},'Что с ней делать'),field('Решение',action),mergeBox,
      field('Почему',reason),submit);
    action.addEventListener('change',async()=>{
      mergeBox.hidden=action.value!=='merge';
      document.querySelectorAll('#fb-detail .fb-split-option').forEach(n=>n.hidden=action.value!=='split');
      if(action.value==='merge'&&!mergeReady){
        try {
          const data=await api('/api/feedback/issues?'+new URLSearchParams({scope,limit:'100'}));
          for(const item of data.issues)if(item.id!==row.id&&item.status!=='DUPLICATE'){
            revisions.set(item.id,item.revision);source.append(el('option',{value:item.id},item.title+' ('+count(item.observation_count,'сообщение','сообщения','сообщений')+')'));
          }
          mergeReady=true;give(source);
        }catch(e){error(sourceStatus,e);}
      }
    });
    form.addEventListener('submit',async e=>{
      e.preventDefault();if(!action.value||!reason.value.trim())return;
      const payload={action:action.value,expected_revision:row.revision,reason:reason.value};
      if(action.value==='merge'){
        if(!source.value||!revisions.has(source.value)){notice.textContent='Выберите другую жалобу';return;}
        payload.source_issue_id=source.value;payload.source_revision=revisions.get(source.value);
      }
      if(action.value==='split'){
        payload.observation_ids=Array.from(document.querySelectorAll('#fb-detail .fb-split-check:checked'),n=>n.dataset.observation);
        if(!payload.observation_ids.length||payload.observation_ids.length===row.observation_total){notice.textContent='Отметьте часть сообщений: хотя бы одно должно остаться здесь';return;}
      }
      submit.disabled=true;
      try{const result=await write('/api/feedback/issues/'+encodeURIComponent(row.id)+'/decisions',scope,payload,'decision:'+row.id,form);
        await loadList();await openIssue(scope,result.issue_id);
      }catch(e){error(notice,e);}finally{submit.disabled=false;}
    });
    return form;
  }

  window.BBFeedback={render,open(projectId,context=null){desiredScope=projectId?'project:'+projectId:'all';desiredContext=context;document.querySelector('.nav-item[data-view="feedback"]')?.click();}};
})();
