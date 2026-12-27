const fs = require('node:fs');
const { spawnSync } = require('node:child_process');
const { isDeepStrictEqual: equal } = require('node:util');
let createGame;
let step;
try { ({ createGame, step } = require('./game.js')); } catch { /* every check fails */ }

const cells = (text) => text.split(' ').map((pair) => { const [x, y] = pair.split(',').map(Number); return { x, y }; });
const state = (snake, more = {}) => ({
  width: 6, height: 5, snake: cells(snake), direction: 'right', food: { x: 5, y: 4 }, score: 0, over: false, won: false, ...more,
});
const plain = (value) => JSON.parse(JSON.stringify(value));
const moved = (from, direction, wanted, random) => equal(plain(step(from, direction, random).snake), cells(wanted));

const checks = {
  first_state() {
    const game = plain(createGame({ width: 9, height: 7, random: () => 0 }));
    return equal(game, { width: 9, height: 7, snake: cells('4,3 3,3 2,3'), direction: 'right', food: { x: 0, y: 0 }, score: 0, over: false, won: false });
  },
  food_on_a_free_cell() {
    let calls = 0;
    const at = (value) => plain(createGame({ width: 6, height: 5, random: () => { calls += 1; return value; } }).food);
    // 27 free cells; number 13 is the first one after the snake at 1,2 2,2 3,2
    return equal(at(13 / 27 + 0.001), { x: 4, y: 2 }) && equal(at(0.999), { x: 5, y: 4 }) && calls === 2 && Boolean(createGame({ width: 6, height: 5 }).food);
  },
  moves() {
    return moved(state('3,2 2,2 1,2'), undefined, '4,2 3,2 2,2') && moved(state('3,2 2,2 1,2'), 'up', '3,1 3,2 2,2')
      && moved(state('3,2 2,2 1,2'), 'down', '3,3 3,2 2,2') && step(state('3,2 2,2 1,2'), 'up').direction === 'up';
  },
  opposite_is_ignored() {
    const next = step(state('3,2 2,2 1,2'), 'left');
    return moved(state('3,2 2,2 1,2'), 'left', '4,2 3,2 2,2') && next.direction === 'right' && !next.over;
  },
  eats() {
    const next = plain(step(state('3,2 2,2 1,2', { food: { x: 4, y: 2 }, score: 4 }), 'right', () => 0));
    return equal(next.snake, cells('4,2 3,2 2,2 1,2')) && next.score === 5 && equal(next.food, { x: 0, y: 0 }) && !next.over && !next.won;
  },
  random_only_for_new_food() {
    let calls = 0;
    const random = () => { calls += 1; return 0; };
    step(state('3,2 2,2 1,2'), 'right', random);
    if (calls !== 0) return false;
    step(state('3,2 2,2 1,2', { food: { x: 4, y: 2 } }), 'right', random);
    return calls === 1;
  },
  walls() {
    return [['5,2 4,2 3,2', 'right'], ['3,0 3,1 3,2', 'up'], ['0,2 0,1 0,0', 'left'], ['3,4 3,3 3,2', 'down']].every(([snake, direction]) => {
      const start = state(snake, { direction, score: 3, food: { x: 1, y: 1 } });
      const next = plain(step(start));
      return next.over && !next.won && equal(next.snake, cells(snake)) && next.score === 3 && equal(next.food, { x: 1, y: 1 });
    });
  },
  bites_itself() {
    const next = plain(step(state('2,2 3,2 3,3 2,3 1,3 1,2', { direction: 'left' }), 'down'));
    return next.over && equal(next.snake, cells('2,2 3,2 3,3 2,3 1,3 1,2'));
  },
  follows_its_tail() {
    const next = plain(step(state('2,2 3,2 3,3 2,3', { direction: 'left' }), 'down'));
    return !next.over && equal(next.snake, cells('2,3 2,2 3,2 3,3'));
  },
  wins() {
    const start = { width: 2, height: 2, snake: cells('0,0 0,1 1,1'), direction: 'up', food: { x: 1, y: 0 }, score: 7, over: false, won: false };
    const next = plain(step(start, 'right', () => 0));
    return next.won === true && next.over === true && next.food === null && next.score === 8 && next.snake.length === 4;
  },
  changes_nothing_that_it_got() {
    const freeze = (value) => { if (value && typeof value === 'object') { Object.values(value).forEach(freeze); Object.freeze(value); } return value; };
    const starts = [state('3,2 2,2 1,2'), state('3,2 2,2 1,2', { food: { x: 4, y: 2 } }), state('5,2 4,2 3,2'), state('3,2 2,2 1,2', { over: true })];
    return starts.every((start) => {
      const before = plain(start);
      const next = step(freeze(start), 'right', () => 0);
      return equal(plain(start), before) && (!start.over || equal(plain(next), before));
    });
  },
  own_tests: () => fs.existsSync('test.js') && fs.readFileSync('test.js', 'utf8').includes('step') && spawnSync(process.execPath, ['test.js']).status === 0,
};
for (const [name, check] of Object.entries(checks)) {
  let good = false;
  try { good = check(); } catch { good = false; }
  console.log('CHECK', name, good ? 'ok' : 'fail');
}
