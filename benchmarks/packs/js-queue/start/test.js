const assert = require('node:assert');
const { Queue } = require('./queue.js');

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

(async () => {
  const queue = new Queue({ concurrency: 2 });
  let running = 0;
  let most = 0;
  const job = (value) => async () => {
    running += 1;
    most = Math.max(most, running);
    await wait(5);
    running -= 1;
    return value;
  };
  assert.deepStrictEqual(await Promise.all([1, 2, 3, 4].map((n) => queue.add(job(n)))), [1, 2, 3, 4]);
  assert.strictEqual(most, 2);
  console.log('all tests passed');
})();
