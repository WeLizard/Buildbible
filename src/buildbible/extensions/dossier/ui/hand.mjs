// How a file of the computer gets into the card of a thing from a place of the page: chosen by a press or dropped on the place it belongs to.
import { el, inside } from '/static/kit/kit.mjs';
import { takesDrop } from '/static/kit/work.mjs';

/** ``hand([{file, role, worn, made_from}])`` opens the window «В карточку вещи». ``chooser`` has to stand somewhere on the page;
 *  ``ask(more, several)`` opens the choice of files, ``drops(node, more, several)`` makes a place that takes them. */
export function filesFor(hand) {
  const chooser = el.file({ multiple: true, hidden: true });
  let wanted = {};
  chooser.addEventListener('change', () => { const files = [...chooser.files]; if (files.length) hand(files.map(file => ({ file, ...wanted }))); });
  return {
    chooser,
    ask(more = {}, several = true) { wanted = more; chooser.multiple = several; chooser.value = ''; chooser.click(); },
    /** ``several``: all that is dropped here belongs here; a place of one file takes the first, the rest are told by their names. */
    drops: (node, more, several = false) => (inside() ? takesDrop(node, () => true, (file, all) => hand(all.map((f, i) => (several || !i ? { file: f, ...more } : { file: f })))) : node),
  };
}
