import { linkOf, pinFor, reviewOptions } from './character-resources.mjs';

const versionName = f => ({
  approved: 'Принятая', waiting: 'На приёмке', candidate: 'Новый результат', outdated: 'Другая основа',
}[f.state]) + ' · ' + f.sha.slice(0, 8);

export function rigCard(ctx, picker, openModel, report) {
  const { env, moves, B, press, relay } = ctx;
  const { el, setChildren } = env;
  const box = el('details', { class: 'rb-resource', hidden: true });
  const title = el('summary');
  const body = el('div', { class: 'rb-picker' });
  box.append(title, body);
  const text = (value, css = 'rb-muted') => el('p', { class: css }, value);
  const loaded = () => B.file && picker.link(B.file.key);
  const expected = key => {
    const link = picker.link(key);
    return (link?.manual === key && moves.state.data?.ways?.[link.track]?.character_sha256) || pinFor(env.files(), key);
  };
  function refresh(file) {
    const link = file && picker.link(file.key);
    if (file && !env.files().readingResources && !env.files().resourceError) env.forCard?.(link?.card);
    box.hidden = !link?.card;
    if (box.hidden) { box.open = false; setChildren(body); return; }
    const { card, manual, newer, related, incoming, effective, resources } = link;
    const here = resources.find(f => f.path === file.key);
    const pending = incoming.filter(v => v.state !== 'outdated');
    const changed = effective && effective !== file.key;
    const deps = card.used_by || [];
    const stale = deps.filter(d => d.stale);
    const state = manual === file.key ? 'Назначено' : here ? versionName(here).split(' · ')[0] : 'По имени';
    title.textContent = 'Карточка · ' + state + (pending.length ? ' · +' + pending.length : '');
    const stable = env.pid(), move = { track: link.track };
    const assign = async clear => {
      if (env.pid() !== stable || B.file !== file) return;
      const ok = await relay.setWay(move, { character: clear ? '' : file.key, character_sha256: clear ? '' : file.sha256 });
      if (env.pid() !== stable || B.file !== file || !ok) return;
      picker.filter(true); refresh(file);
      report(clear ? 'Включён выбор по карточке.' : 'Модель закреплена за движениями персонажа.');
    };
    setChildren(body,
      press('Открыть карточку · ' + card.name, () => env.openThing(card.thing), { cls: 'is-low' }),
      text(card.steps.map(s => s.title).join(' → ')),
      related.length ? el('details', {}, el('summary', {}, 'Связанные движения · ' + related.length),
        text(related.join(' · '))) : null,
      deps.length ? text('Используют · ' + deps.map(d => d.name).join(', ')) : null,
      stale.length ? text('Перепроверить · ' + stale.map(d => d.name).join(', '), 'rb-warn') : null,
      newer === file.key ? text('В движениях закреплена прежняя версия.', 'rb-warn') : changed ? text('В движениях используется другая версия.', 'rb-warn') : null,
      newer && newer !== file.key ? text('Модель с тех пор обновилась.', 'rb-warn') : null,
      newer && newer !== file.key ? press('Открыть новую версию', () => openModel(newer), { hint: newer }) : null,
      resources.filter(v => v.path !== file.key).map(v =>
        press(versionName(v), () => openModel(v.path), { hint: v.file })),
      !here && (!manual || newer === file.key) && file.sha256 ? press('Закрепить для движений', () => assign(false),
        { hint: 'Использовать эту версию для всей группы. Оценки не изменятся.' }) : null,
      manual ? press('Выбирать по карточке', () => assign(true), { hint: 'Снять назначение для группы' }) : null,
      env.toThing && file.sha256 && (!here || here.state === 'candidate') ?
        press('Передать риг в карточку', () => env.toThing([{ from: file.key, role: 'rig' }], '', card.thing)) : null);
  }
  function open(card, key, exactSha = '') {
    const data = moves.state.data, index = env.files();
    const link = linkOf(index, data, '', card.thing);
    const inbox = link?.incoming.filter(v => v.state !== 'outdated') || [];
    const chosen = key || link?.effective || (!link?.conflict && !link?.approved.length && inbox.length === 1 && inbox[0].path);
    if (chosen) return openModel(chosen, exactSha);
    picker.focusCard(card.name);
  }
  function snapshot() {
    const link = loaded();
    return link?.card ? { thing: link.card.thing, role: 'rig', base: link.card.version, track: link.track } : null;
  }
  function candidates(series) {
    const snapshot = series.revisions[0].snapshot;
    return reviewOptions(env.files(), moves.state.data, snapshot, series.revisions)
      .map(f => ({ key: f.path, sha: f.sha, title: versionName(f) }));
  }
  return { box, refresh, open, snapshot, candidates, expected };
}
