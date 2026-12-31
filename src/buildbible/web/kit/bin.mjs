// Files of the project go to its bin from any tool that shows them. What depends on them is looked at first, and what the Studio
// holds itself stays (extensions/workbench/bin_preflight.py decides); the bin gives everything back with its marks.

/**
 * `act(action, payload)` asks the review board; `files`: [{key, modified}], the first is the one he looks at; `sure(rows)` asks
 * him about the files by name, when there is something to ask. → {item, bin}: what lies in the bin now and how many there are.
 */
export async function toBin(act, files, sure) {
  const [first] = files, selection = { keys: files.map(f => f.key), before: new Date().toISOString(), verdict: 'all' };
  const plan = await act('plan_bin', selection);
  const stop = plan.rows.find(row => row.group === 'blocked');
  if (stop) throw new Error([stop.key === first.key ? '' : stop.key, ...plan.warnings, ...stop.blockers].filter(Boolean).join(' · '));
  const seen = plan.rows.find(row => row.key === first.key);
  if (!seen || Math.abs(seen.modified_ns / 1e9 - first.modified) > .01) throw new Error('Файл изменился. Обновите список.');
  if (plan.totals.confirm.count && !await sure(plan.rows)) return null;
  return act('bin_file', { ...selection, token: plan.token, confirm_external: true });
}
export const giveBack = (act, item) => act('return_file', { id: item.id });
