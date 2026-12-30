// The tab History: one row for every batch.
import { $, fold, make, megabytes, minutes, number } from './dom.js';
import { ownScreen, post } from './machine.js';

// How tight the timing of a batch was, as one more small line. Batches from before version 2.1.0 have none.
// \u00a0 is a space at which the line is not broken: a number stays with its unit.
function timing(batch) {
  const t = batch.timing;
  if (!t || !t.age_ms || !t.left_ms || !t.decisions) return [];
  const ms = value => (+value).toFixed(1);
  const count = (n, word) => number(n) + ' ' + word + (n == 1 ? '' : 's');
  return [make('small', {
    textContent: 'Pictures ' + ms(t.age_ms[0]) + '\u00a0ms old (oldest ' + ms(t.age_ms[2]) + '), '
      + ms(t.left_ms[0]) + '\u00a0ms left to decide (least ' + ms(t.left_ms[2]) + '), '
      + Math.round(100 * t.hurried / t.decisions) + '\u00a0% decided in a hurry, '
      + count(+t.skipped, 'picture') + ' skipped, ' + count(+t.too_late + +t.late_at_pico, 'puff') + ' too late' })];
}

// What the owner counted by hand in the two boxes of a batch, in words.
const counted = c => 'Counted by hand: ' + number(c.kept[1]) + ' pale of ' + number(c.kept[0]) + ' kept, '
  + number(c.out[1]) + ' good of ' + number(c.out[0]) + ' blown out';

// A batch with collected data: how much there is, a link that fetches it, and a place for what a look through
// the two boxes gave. Returns what goes into the row, and what goes below it.
function collected(batch) {
  const d = batch.data;
  if (!d) return [[], []];
  const fields = ['Good box: beans looked at', 'pale ones among them', 'Box for pale beans: beans looked at', 'good ones among them']
    .map((words, i) => {
      const field = make('input', { className: 'in', maxLength: 6, autocomplete: 'off', value: d.checked ? [...d.checked.kept, ...d.checked.out][i] : '' });
      field.setAttribute('aria-label', words);
      field.setAttribute('inputmode', 'numeric');
      field.dataset.n = 1;
      return make('label', {}, words, field);
    });
  const said = make('small', { textContent: d.checked ? counted(d.checked) : '' });
  const form = make('div', { className: 'chk', hidden: true },
    make('p', { className: 'dim', textContent: 'Look through a handful of each box and count. This tells later how right the machine was.' }),
    make('div', { className: 'chk4' }, ...fields),
    make('button', {
      className: 'b s',
      textContent: 'Save',
      onclick: async () => {
        const n = fields.map(label => +label.lastChild.value.trim() || 0);
        if (await post('/checked', { batch: batch.batch, kept: n.slice(0, 2), out: n.slice(2) })) loadHistory();
      },
    }));
  const open = make('button', {
    className: 'lk',
    textContent: d.checked ? 'Change the count' : 'Count by hand',
    onclick: () => fold(form, form.hidden),
  });
  const about = 'Data: ' + (d.beans ? number(d.beans) + ' beans, ' : '') + megabytes(d.mb);
  const links = [open];
  // The screen of the machine itself has nowhere to put a file.
  if (!ownScreen) links.unshift(make('a', { className: 'lk', textContent: 'Download', href: '/collected/' + batch.batch + '.zip', download: '' }));
  return [[make('small', { className: 'dat' }, about, ...links), ...(d.checked ? [said] : [])], [form]];
}

let shown = '';                   // what the list was made from
export async function loadHistory() {
  let batches = [];
  try {
    batches = await (await fetch('/history')).json();
  } catch (e) {
    // no answer: the list stays empty
  }
  const news = JSON.stringify(batches);
  if (news == shown) return;                                // nothing new: the list stays as it is
  shown = news;
  $('none').hidden = batches.length > 0;
  $('list').replaceChildren(...batches.map((batch, i) => {
    const end = batch.finished == 'yes' ? '' : batch.finished == 'failed' ? 'did not finish' : 'stopped';
    const about = [batch.profile, batch.start, minutes(+batch.seconds), end].filter(Boolean).join(', ');
    const [inRow, below] = collected(batch);
    return make('div', { className: 'li' + (i < 12 ? ' in_' : ''), style: '--i:' + i },
      make('div', { className: 'it' },
        make('div', {},
          make('b', { textContent: batch.name || 'No name' }),
          make('small', { textContent: about }),
          ...timing(batch),
          ...inRow),
        make('div', { className: 'r' },
          make('b', { textContent: (100 * batch.quakers / batch.beans).toFixed(1) + ' %' }),
          make('small', { textContent: number(+batch.quakers) + ' of ' + number(+batch.beans) + ' out' }))),
      ...below);
  }));
}
