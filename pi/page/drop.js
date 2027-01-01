// The drop test on the page Debug: one bean at a time falls past the cameras. For each one the page shows
// its whole fall in one picture per camera, in how many pictures it was seen, its brightness and its speed.
import { $, attribute, make, write } from './dom.js';
import { busy, machine, post } from './machine.js';

let chosen = 0;                   // the bean that is shown. 0: always the newest

export function startDrops() {
  $('dgo').onclick = () => {
    chosen = 0;
    post(running() ? '/stop' : '/start', { job: 'drop' });
    $('dshow').scrollIntoView({ block: 'nearest' });
  };
}

const running = () => machine.job == 'drop' && busy();
const light = bean => ['A', 'B'].map(camera => bean[camera] ? Math.round(bean[camera].light) : '?').join(' / ');

// L, a, b as the style sheet wants them. The pictures are dark, so the circle is shown brighter than it was seen.
function tint(bean) {
  const { light: l, a, b } = bean.A || bean.B;
  return `lab(${Math.min(100, l * 1.2)}% ${a} ${b})`;
}

function verdict(bean) {
  const turned = ['A', 'B'].filter(camera => bean[camera] && bean[camera].along === false);
  if (turned.length) return `Camera ${turned.join(' and ')} must be turned by a quarter: the bean falls across its picture.`;
  const blind = ['A', 'B'].filter(camera => !bean[camera]);
  if (blind.length) return `Camera ${blind[0]} did not see it.`;
  return bean.good ? 'Both cameras saw it well enough to sort it.' : 'Seen in too few pictures to sort it.';
}

export function drawDrops() {
  const drop = machine.drop;
  const on = running();
  write($('dgo'), on ? 'Stop' : 'Start');
  $('dshow').hidden = !drop;
  if (!drop) return;
  const beans = drop.beans;
  const bean = beans.find(each => each.n == chosen) || beans[beans.length - 1];
  const waiting = machine.state == 'starting' ? 'Starting the cameras. Keep everything out of their view.'
    : drop.stays ? 'Something stays in view. Take it away.' : on ? 'Drop one bean.' : '';
  write($('dsay'), machine.job == 'drop' && machine.error ? machine.error
    : bean && !drop.stays ? `Bean ${bean.n}: ${verdict(bean)}` : waiting);
  $('dpics').hidden = !bean;
  if (!bean) return $('dlist').replaceChildren();

  for (const camera of 'AB') {
    const seen = bean[camera];
    const picture = $('d' + camera);
    picture.hidden = !seen;
    if (seen) attribute(picture, 'src', `/drop/${bean.n}${camera}?${machine.batch_id}`);
    write($('dt' + camera), camera + '   ' + (seen ? [seen.pictures + (seen.pictures == 1 ? ' picture' : ' pictures'), 'Brightness ' + Math.round(seen.light),
      ...seen.speed ? [seen.speed.toFixed(1) + ' m/s'] : []].join('   ') : 'not seen'));
  }
  const list = $('dlist');
  const key = beans.map(each => each.n).join();
  if (list.dataset.key != key) {
    list.dataset.key = key;
    list.replaceChildren(...beans.slice().reverse().map(each => {
      const dot = make('i');
      dot.style.background = tint(each);
      const button = make('button', { onclick: () => {
        chosen = each.n;
        drawDrops();
      } }, dot, `${each.n}:  ${light(each)}`);
      button.dataset.n = each.n;
      return button;
    }));
  }
  for (const button of list.children) attribute(button, 'aria-pressed', button.dataset.n == bean.n);
}
