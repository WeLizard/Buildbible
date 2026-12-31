// The conveyor owns the decision. A name can connect a movement group to one
// unambiguous card in this project, never promote an incoming file to approved.
const norm = value => String(value || '').trim().toLowerCase();
const glb = item => /\.glb$/i.test(item.path);
export const folder = /(?:^|\/)(?:characters?|heroes|npcs?|rigs?)\//i;
export const technical = /(?:^|[/_.-])(?:animations?|clips?|mocap|performance|references?|previews?|accessories|props?|exports?|checks?|tests?|backup|bak|prev|previous|old|archive|tmp|orig|v\d+)(?=[/_.-]|$)/i;
export const stem = file => norm(file.name).replace(/\.[^.]+$/, '');

/** The models that are a character by their name: the stand of the rig offers them and his movements are put on them.
 *  The best of them and its peers, a file in a folder of characters has no peers outside of such folders. */
export function namesakes(names, files, best) {
  const named = files.filter(f => names.includes(stem(f)) && !technical.test(f.path)), first = best(names, named);
  return first ? [first, ...named.filter(f => f !== first && folder.test(f.path) === folder.test(first.path))] : [];
}
const versions = (slot, state) => (slot?.[state] || []).filter(glb).map(f => ({ ...f, state }));

// A model under review is a candidate: nothing moves on to it by itself.
const COPY = /^companion:assets\/(?!review-)([^/]+)\/revs\//;

const copyOf = (index, key) => { const name = COPY.exec(key)?.[1]; return name && index.assets?.find(a => a.asset === name); };
const placeOf = copy => (copy.behind ? copy.behind.source + ':' + copy.behind.path : 'companion:' + copy.file);
const putBack = copy => (copy.log || []).filter(e => e.action !== 'binned' && e.action !== 'returned').at(-1)?.action === 'undo';

/** The character given to a group. A copy is given as a model, not as one frozen version of it, so its news come by themselves;
 *  only a version fixed together with its content stays, and `newer` tells what has come after it. */
export function givenOf(index, way) {
  const key = way?.character || '', copy = copyOf(index, key), now = copy ? placeOf(copy) : key;
  if (!way?.character_sha256) return { key: now, newer: '' };
  return { key, newer: now === key || putBack(copy) ? '' : now };
}

// A card may have a first result before it has any movement codes.
export function rigGroups(index, data) {
  const groups = [...(data?.groups || [])];
  const known = new Set(groups.map(g => characterLink(index, data, g).card?.thing));
  for (const card of index.resources || []) {
    if (card.kind !== 'character' || known.has(card.thing) || !card.roles?.rig) continue;
    groups.push({ title: card.name, thing: card.thing, track: null });
  }
  return groups;
}

export function characterLink(index, data, group) {
  const way = group.track === null ? {} : data?.ways?.[group.track || 'all'] || {};
  const cards = (index.resources || []).filter(r => r.kind === 'character');
  const matches = cards.filter(r => group.thing ? r.thing === group.thing : norm(r.name) === norm(group.title));
  const card = matches.length === 1 ? matches[0] : null;
  const slot = card?.roles?.rig;
  const approved = versions(slot, 'approved');
  const incoming = [...versions(slot, 'waiting'), ...versions(slot, 'candidate'), ...versions(slot, 'outdated')];
  const conflict = Boolean(matches.length > 1 || (group.thing && !card) || card?.missing || card?.temporary);
  const { key: manual, newer } = givenOf(index, way);
  const effective = manual || (!conflict && approved.length === 1 ? approved[0].path : '');
  const rows = (data?.movements || []).filter(row => row.track === group.track);
  return { track: group.track, title: group.title, card, manual, newer, effective, approved, incoming,
    conflict, related: rows.map(row => row.code), resources: [...approved, ...incoming] };
}

export function linkOf(index, data, key, thing) {
  if (!key && !thing) return null;
  const links = rigGroups(index, data).map(group => characterLink(index, data, group));
  const exact = links.filter(link => thing ? link.card?.thing === thing :
    link.manual === key || link.newer === key || link.resources.some(r => r.path === key));
  return exact.length === 1 ? exact[0] : null;
}

export function pinFor(index, key) {
  for (const card of index.resources || []) {
    const versions = card.roles?.rig || {};
    for (const rows of Object.values(versions)) {
      const file = rows.find(row => row.path === key);
      if (file) return file.sha;
    }
  }
  return index.models.find(f => f.source + ':' + f.path === key)?.pack?.sha;
}

export function movementCharacter(index, data, movement, fallback) {
  const group = data?.groups?.find(g => g.track === movement.track) || movement;
  const link = characterLink(index, data, group);
  if (link.effective) {
    const split = link.effective.indexOf(':');
    if (split < 1) return null;
    const sha = data?.ways?.[group.track || 'all']?.character_sha256 || pinFor(index, link.effective);
    return { root: link.effective.slice(0, split), path: link.effective.slice(split + 1),
      ...(sha ? { expectedSha: sha } : {}), ...(link.newer ? { newer: link.newer } : {}) };
  }
  if (group.thing || link.conflict || link.approved.length || link.incoming.length || index.resourceError || index.readingResources) return null;
  const known = index.rigChoices?.get(group.track);
  if (known) return known.length === 1 ? { root: known[0].source, path: known[0].path } : null;
  // Old projects can have a named source but no package. Never take a package
  // under review, a kept candidate, or an arbitrary namesake by timestamp.
  const possible = index.models.filter(f => !f.pack && f.source !== 'companion' && f.name && !f.temp);
  const names = [...(movement.names || []), group.title].map(norm);
  // A GLB has its pictures inside and is what the stand opens; an engine keeps its own copy of the other formats. Files of one size are taken
  // for copies, and the newest of them goes: a model saved anew may keep its size. Of different ones a person chooses.
  const named = namesakes(names, possible, fallback), whole = named.filter(glb), found = whole.length ? whole : named;
  if (!found.length || found.some(f => f !== found[0] && !(f.size && f.size === found[0].size))) return null;
  const { source, path } = found.reduce((a, b) => (b.modified || 0) > (a.modified || 0) ? b : a);
  return { root: source, path };
}

export function reviewOptions(index, data, snapshot, revisions) {
  const thing = snapshot.resource?.thing;
  const link = linkOf(index, data, snapshot.model?.key, thing);
  if (!link || link.conflict) return [];
  const used = new Set(revisions.map(r => r.sha256));
  return link.resources.filter(f => f.state !== 'outdated' && !used.has(f.sha));
}
