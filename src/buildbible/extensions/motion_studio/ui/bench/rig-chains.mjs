// Groups come from the bound profile. Choosing FK selects a real joint on this
// limb. The pose solver owns the IK → FK handoff on the first actual edit.
const faceAreas = { brow: 'Брови', lid: 'Веки', gaze: 'Взгляд', lip: 'Губы', jaw: 'Челюсть', face: 'Остальные каналы' };
const groupOf = c => c.area || c.limb || (c.mode === 'ik' ? c.id : c.kind);

export function rigChains({ el, press, channels, face, choose, pin }) {
  const groups = new Map(), bindings = [], contacts = [];
  for (const c of channels) {
    const id = groupOf(c);
    if (!groups.has(id)) groups.set(id, []);
    groups.get(id).push(c);
  }
  const tree = el('div', { class: 'rb-chains', role: 'group', 'aria-label': face ? 'Области лица' : 'Цепи рига' });
  for (const [id, members] of groups) {
    const primary = members.find(c => c.mode === 'ik' || c.drag) || members[0];
    const name = face ? faceAreas[id] : primary.label.split(' · ')[0];
    const title = press(name, () => choose(primary.id), { cls: 'rb-chain-name', active: false });
    const row = el('div', { class: 'rb-chain', 'data-rig-group': id }, title);
    const choices = [];
    if (primary.mode === 'ik') {
      for (const mode of ['ik', 'fk']) {
        const joint = members.find(c => c.mode === mode && (mode === 'ik' || c.limb === id));
        if (!joint) continue;
        const button = press(mode.toUpperCase(), () => choose(joint.id), {
          cls: 'rb-switch', hint: joint.label, active: false,
        });
        button.setAttribute('aria-label', name + ' · ' + mode.toUpperCase());
        choices.push({ mode, button }); row.append(button);
      }
    } else {
      row.append(el('span', { class: 'rb-chain-detail' }, face ? members.length : primary.mode === 'fk' ? 'FK' : 'XYZ'));
    }
    bindings.push({ members, row, title, choices });
    tree.append(row);
  }

  const support = el('div', { class: 'rb-contacts' });
  for (const c of channels.filter(c => c.mode === 'ik').sort((a, b) => Number(b.stands) - Number(a.stands))) {
    const name = press(c.label, () => choose(c.id), { cls: 'rb-contact-name', hint: 'Выбрать цель IK' });
    const row = el('div', { class: 'rb-contact', 'data-rig-contact': c.id }, name);
    for (const [key, icon, caption] of [['position', 'pin', 'положение'], ['orientation', 'turn', 'поворот']]) {
      const label = 'Закрепить ' + caption + ' · ' + c.label;
      const button = press('', () => pin(c.id, key), { active: false, icon, hint: label });
      button.setAttribute('aria-label', label);
      button.dataset.pin = key;
      contacts.push({ button, id: c.id, key }); row.append(button);
    }
    support.append(row);
  }
  function sync(selected, points) {
    for (const { members, row, title, choices } of bindings) {
      const c = members.find(item => item.id === selected);
      row.classList.toggle('is-current', Boolean(c));
      title.setAttribute('aria-pressed', String(Boolean(c)));
      for (const { mode, button } of choices) button.setAttribute('aria-pressed', String(c?.mode === mode));
    }
    for (const { button, id, key } of contacts) {
      const h = points.find(item => item.id === id);
      button.setAttribute('aria-pressed', String(Boolean(h?.pin[key])));
    }
  }
  return { tree, support: contacts.length ? support : null, sync };
}
