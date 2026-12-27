const MOVES = { up: [0, -1], down: [0, 1], left: [-1, 0], right: [1, 0] };
const OPPOSITE = { up: 'down', down: 'up', left: 'right', right: 'left' };

function newFood({ width, height }, snake, random = Math.random) {
  const taken = new Set(snake.map(({ x, y }) => y * width + x));
  const free = [];
  for (let at = 0; at < width * height; at += 1) if (!taken.has(at)) free.push(at);
  if (!free.length) return null;
  const at = free[Math.floor(random() * free.length)];
  return { x: at % width, y: Math.floor(at / width) };
}

function createGame({ width, height, random }) {
  const x = Math.floor(width / 2);
  const y = Math.floor(height / 2);
  const snake = [0, 1, 2].map((back) => ({ x: x - back, y }));
  return { width, height, snake, direction: 'right', food: newFood({ width, height }, snake, random), score: 0, over: false, won: false };
}

function step(state, wanted, random) {
  if (state.over) return structuredClone(state);
  const direction = wanted && wanted !== OPPOSITE[state.direction] ? wanted : state.direction;
  const [dx, dy] = MOVES[direction];
  const head = { x: state.snake[0].x + dx, y: state.snake[0].y + dy };
  const same = (cell) => cell && cell.x === head.x && cell.y === head.y;
  const eats = same(state.food);
  const body = eats ? state.snake : state.snake.slice(0, -1);
  if (head.x < 0 || head.y < 0 || head.x >= state.width || head.y >= state.height || body.some(same)) {
    return { ...structuredClone(state), direction, over: true };
  }
  const snake = [head, ...body.map((cell) => ({ ...cell }))];
  if (!eats) return { ...structuredClone(state), snake, direction };
  const food = newFood(state, snake, random);
  return { ...state, snake, direction, food, score: state.score + 1, over: !food, won: !food };
}

module.exports = { createGame, step };
