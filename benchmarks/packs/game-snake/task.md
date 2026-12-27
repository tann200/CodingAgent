Write the rules of a snake game in `game.js` (CommonJS). `index.html` already draws the game and calls these two functions. Read it first; do not change it. `node test.js` has to run your tests; write them.

`createGame({ width, height, random })` returns the first state:
`{ width, height, snake, direction, food, score, over, won }`
- `snake`: list of `{ x, y }`, the head first. It starts with 3 cells in row `Math.floor(height / 2)`, the head at `x = Math.floor(width / 2)`, the body to the left of it. `direction` is `'right'`, `score` 0, `over` and `won` are `false`. The top left cell is `x: 0, y: 0`; `up` makes `y` smaller.
- `food`: `{ x, y }` on a free cell. List the free cells row by row from the top left; the food is number `Math.floor(random() * free.length)` of that list, counted from 0. `random` works like `Math.random` and is used exactly once for each new food. Without `random`, `Math.random` is used.

`step(state, direction, random)` returns the next state and never changes the state that it got:
- `direction` is `'up'`, `'down'`, `'left'`, `'right'` or nothing (then the snake goes straight on). The opposite of the present direction is ignored: the snake goes straight on.
- On food, the snake gets one cell longer, `score` rises by 1, and new food appears on a cell that is free after the move.
- If the snake would leave the field or bite itself, `over` becomes `true` and `snake`, `score` and `food` stay as they are. The cell that the end of the tail leaves in the same step is free, so moving there is allowed.
- When there is no free cell for new food, `food` is `null`, and `won` and `over` are `true`.
- When `over` is already `true`, `step` returns an equal state.
