// The tab History: one row for every batch.
import { $, make, minutes, number } from './dom.js';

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

export async function loadHistory() {
  let batches = [];
  try {
    batches = await (await fetch('/history')).json();
  } catch (e) {
    // no answer: the list stays empty
  }
  $('none').hidden = batches.length > 0;
  $('list').replaceChildren(...batches.map((batch, i) => {
    const end = batch.finished == 'yes' ? '' : batch.finished == 'failed' ? 'did not finish' : 'stopped';
    const about = [batch.profile, batch.start, minutes(+batch.seconds), end].filter(Boolean).join(', ');
    return make('div', { className: 'li' + (i < 12 ? ' in_' : ''), style: '--i:' + i },
      make('div', { className: 'it' },
        make('div', {},
          make('b', { textContent: batch.name || 'No name' }),
          make('small', { textContent: about }),
          ...timing(batch)),
        make('div', { className: 'r' },
          make('b', { textContent: (100 * batch.quakers / batch.beans).toFixed(1) + ' %' }),
          make('small', { textContent: number(+batch.quakers) + ' of ' + number(+batch.beans) + ' out' }))));
  }));
}
