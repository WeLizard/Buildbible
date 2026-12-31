// The profile of a face: how far this very person goes in every direction, taken once off one to four short videos. With it a reading is
// measured by the person and not by everybody. The window tells what the profiles know and makes a new one.
import { button, count, el, link, redraw, setChildren, stem, when, windowOf } from '/static/kit/kit.mjs';
import { orders } from '/static/kit/work.mjs';
import { profileTitle, waitingProfiles } from './rules.mjs';

const MOST = 4, MODE = 'profile';

/** ``shelf()`` — what the page knows now, ``again()`` reads it anew, ``chosen()`` and ``pick(asset)`` — the profile the readings go with, ``bring(take)`` asks for a video. */
export function profilesOf(project, { shelf, again, chosen, pick, bring }) {
  const F = { takes: [], name: '', said: '', jobs: [] }, box = el('div', { class: 'fv-order' });
  let paint = () => {};
  const desk = orders(project, {
    box, mode: () => MODE, mark: () => F.name,
    of: () => ({ words: 'Сделать профиль', sign: 'face', problem: shelf()?.problem || '', refusal: !F.takes.length ? 'Выберите хотя бы один дубль' : stem(F.name, '') ? '' : 'Напишите, чьё это лицо',
      order: async () => ({ operation: 'face-calibrate', inputs: Object.fromEntries(F.takes.map((ref, i) => [`take${i + 1}`, ref])), params: {} }) }),
    done: (_, job, name) => keep(job.id, name),
  });
  async function keep(job, name) {
    const asset = await project.keep(job, 'profile', `face-profile-${stem(name, 'new')}`);
    await again(); pick(asset); Object.assign(F, { takes: [], name: '' }); paint();
  }

  function open() {
    const own = el('ul', { class: 'k-list fv-profiles' }), takes = el('ul', { class: 'k-list fv-takes' }), left = el('div', {});
    const name = el.textBox({ placeholder: 'Чьё лицо', 'aria-label': 'Чьё это лицо', maxlength: 40, value: F.name, on: { input: () => { F.name = name.value; desk.paint(); } } });
    const row = (title, about, on, act, more = null) => el('li', { class: 'k-row' }, el.action({ class: 'k-row-main', 'data-id': title, 'aria-pressed': String(on), on: act }, el('span', {}, title), el('small', {}, about)), more);
    paint = () => {
      const told = shelf() || { profiles: [], videos: [] }, waiting = waitingProfiles(F.jobs, told.profiles);
      if (name.value !== F.name) name.value = F.name;
      redraw(own, () => setChildren(own, row('Без профиля', 'Лицо меряется по общей мерке', !chosen(), () => { pick(''); paint(); }),
        told.profiles.map(p => row(profileTitle(p.asset), [`усилено ${count(p.gain || 0, 'движение', 'движения', 'движений')}`, p.off?.length ? `не было в дублях: ${p.off.join(', ')}` : '', when(p.at)].filter(Boolean).join('; '), chosen() === p.asset, () => { pick(p.asset); paint(); }))));
      redraw(left, () => setChildren(left, waiting.length ? el.note({}, 'Готов, но не сохранён: ', waiting.map(j => link(`профиль от ${when(j.receipt?.at || j.at)}`, () => keep(j.id, F.name || 'new').catch(e => desk.fail(MODE, e.message))))) : null));
      redraw(takes, () => setChildren(takes, told.videos.map(v => { const ref = `${v.asset}@${v.sha}`, n = F.takes.indexOf(ref); return el('li', { class: 'k-row' }, el.toggle({ class: 'fv-take' }, el.check({ 'data-id': ref, checked: n >= 0, disabled: n < 0 && F.takes.length >= MOST, on: { change: ev => { F.takes = ev.target.checked ? [...F.takes, ref] : F.takes.filter(t => t !== ref); paint(); } } }), el('span', {}, v.name), n >= 0 ? el('small', {}, `дубль ${n + 1}`) : null)); }),
        told.videos.length ? null : el('li', {}, el.note({}, 'В BuildBible пока нет роликов этого проекта.'))));
      desk.paint();
    };
    windowOf('Профиль лица', [own, el('h3', {}, 'Новый профиль'),
      el.note({}, 'Запишите одного человека (или персонажа) в одном-четырёх коротких роликах. Первый начинается со спокойного лица, дальше все крайности: брови вверх и вниз, глаза закрыты и широко открыты, улыбка, рот нараспашку, губы трубочкой, голова в стороны.'),
      takes, el('div', { class: 'fv-line-of' }, button('Загрузить дубль', { class: 'is-small', on: () => bring(ref => { if (F.takes.length < MOST) F.takes.push(ref); paint(); }) }, 'plus'), name), left, box], { class: 'fv-profile', shut: () => { paint = () => {}; } });
    paint();
  }
  return {
    open,
    /** The jobs have been read: a calibration under way is followed, a finished one that was not kept is offered. */
    resume(jobs) { F.jobs = jobs; desk.resume(jobs, { [MODE]: 'face-calibrate' }); paint(); },
  };
}
