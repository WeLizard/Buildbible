// Exact reviewed take and slot-local draft logic. The gate renders it; Jobs remains authoritative.
const JOB = /^j-[a-f0-9]{24}$/;
const SHA = /^[a-f0-9]{64}$/;
const NAME = /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}$/;
const FILE = /^out\/(?:[\p{L}\p{N}_-][\p{L}\p{N}_. -]*\/)*[\p{L}\p{N}_-][\p{L}\p{N}_. -]*$/u;

export const bound = take => Boolean(take?.review || take?.review_required);

export function eligiblePins(take) {
  if (!JOB.test(take?.job || '')) return [];
  return Object.entries(take.outputs || {}).filter(([name,out]) =>
    NAME.test(name) && FILE.test(out?.file || '') && !/\.json$/i.test(out.file) && SHA.test(out.sha || ''),
  ).map(([output,out]) => ({ job:take.job, output, sha:out.sha }));
}

const same = (a,b) => !a && !b || Boolean(a && b && a.job === b.job && a.output === b.output && a.sha === b.sha);

export function readRound(take) {
  const review = take?.review;
  const pins = eligiblePins(take);
  const target = review
    ? pins.find(p => same(p,review.target)) || null
    : (pins.length === 1 ? pins[0] : null);
  const revision = review ? review.revision : 0;
  return { pins,target, locked:Boolean(review), revision,
    draft:typeof review?.draft?.text === 'string' ? review.draft.text : null,
    rounds:Array.isArray(review?.rounds) ? review.rounds : [],
    verdictRound:review?.verdict_round ?? null };
}

export function newEditor(view) {
  return { view, choice:view.target?.output || '', text:view.draft ?? '', observed:null };
}

export const hasLocalDraft = editor => editor.text !== (editor.view.draft ?? '');
const sameVersion = (before,after) => before.revision === after.revision && same(before.target,after.target) &&
  before.pins.length === after.pins.length && before.pins.every((p,i) => same(p,after.pins[i]));

export function syncEditor(editor, view, {acknowledged = false} = {}) {
  if (acknowledged) return newEditor(view);
  if (sameVersion(editor.view,view)) return { ...editor, view, observed:null };
  if (hasLocalDraft(editor) || editor.observed) return { ...editor, observed:view };
  return newEditor(view);
}

export function acceptServerDraft(editor, keepMine) {
  if (!editor.observed) return editor;
  const next = newEditor(editor.observed);
  if (keepMine) next.text = editor.text;
  return next;
}

function exact(editor) {
  if (editor.observed) throw new Error('В другой вкладке появилась новая версия. Сначала сравните черновики.');
  const view = editor.view;
  const target = view.target || (!view.locked && view.pins.find(p => p.output === editor.choice));
  if (!target || !Number.isInteger(view.revision) || view.revision < 0) {
    throw new Error('Не удалось подтвердить точную версию результата для замечания.');
  }
  return target;
}

export function reviewPacket(editor, action) {
  const target = exact(editor);
  const common = { action,expected_revision:editor.view.revision,target };
  if (action === 'draft') {
    if (editor.text.trim().length > 2000) throw new Error('Замечание не должно превышать 2000 символов.');
    return { ...common,text:editor.text };
  }
  if (action === 'submit' || action === 'discard') {
    if (editor.view.draft === null || (action === 'submit' && hasLocalDraft(editor))) {
      throw new Error('Сначала сохраните черновик этого раунда.');
    }
    return common;
  }
  throw new Error('Неизвестное действие для замечания.');
}

export function verdictPacket(editor) {
  const target = exact(editor);
  if (editor.view.draft !== null || !editor.view.rounds.length || hasLocalDraft(editor)) {
    throw new Error('Сначала отправьте раунд или отмените незаконченный черновик.');
  }
  return { review_revision:editor.view.revision,review_target:target };
}

export function retryPacket(take, edits) {
  if (!bound(take)) return Object.keys(edits).length ? {edits} : {};
  if (!['rejected','failed','cancelled'].includes(take.status)) {
    throw new Error('Новый дубль возможен только из последнего отклонённого или незавершённого результата.');
  }
  if (take.status !== 'rejected') return { source_take:take.n,edits };
  return { source_take:take.n,...verdictPacket(newEditor(readRound(take))),edits };
}
