const { Queue } = require('./queue.js');

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const within = (promise, ms = 1000) => Promise.race([promise, wait(ms).then(() => { throw new Error('too slow'); })]);
const fails = () => Promise.reject(new Error('no'));
process.on('unhandledRejection', () => {});
process.on('uncaughtException', () => {});

const checks = {
  async goes_on_after_failures() {
    const queue = new Queue({ concurrency: 2 });
    for (let i = 0; i < 5; i += 1) queue.add(fails).catch(() => {});
    return (await within(queue.add(async () => 7))) === 7;
  },
  async keeps_the_limit() {
    const queue = new Queue({ concurrency: 3, retries: 1 });
    let running = 0;
    let most = 0;
    const jobs = [];
    for (let i = 0; i < 12; i += 1) {
      jobs.push(queue.add(async () => {
        running += 1;
        most = Math.max(most, running);
        await wait(3);
        running -= 1;
        if (i % 3 === 0) throw new Error('x');
      }).catch(() => {}));
    }
    await within(Promise.all(jobs));
    return most === 3;
  },
  async tries_three_times() {
    let tries = 0;
    const queue = new Queue({ retries: 2 });
    await within(queue.add(async () => { tries += 1; throw new Error('x'); }).catch(() => {}));
    return tries === 3;
  },
  async third_try_can_succeed() {
    let tries = 0;
    const queue = new Queue({ retries: 2 });
    return (await within(queue.add(async () => { tries += 1; if (tries < 3) throw new Error('x'); return tries; }))) === 3;
  },
  async rejects_with_the_last_error() {
    let tries = 0;
    const queue = new Queue({ retries: 1 });
    try {
      await within(queue.add(async () => { tries += 1; throw new Error(`try ${tries}`); }));
    } catch (error) {
      return error.message === 'try 2';
    }
    return false;
  },
  async throws_right_away() {
    let tries = 0;
    const queue = new Queue({ retries: 1 });
    const first = queue.add(() => { tries += 1; throw new Error('now'); }).then(() => '', (error) => error.message);
    const second = queue.add(async () => 'fine');
    return (await within(first)) === 'now' && tries === 2 && (await within(second)) === 'fine';
  },
  async idle_waits_for_running_jobs() {
    const queue = new Queue({ concurrency: 2 });
    let done = 0;
    for (let i = 0; i < 3; i += 1) queue.add(async () => { await wait(10); done += 1; });
    await within(queue.onIdle());
    return done === 3;
  },
  async idle_at_once_and_after_failures() {
    const queue = new Queue();
    await within(queue.onIdle(), 200);
    queue.add(fails).catch(() => {});
    await within(queue.onIdle(), 200);
    return true;
  },
  async equal_priority_keeps_order() {
    const queue = new Queue();
    const seen = [];
    const add = (name, options) => queue.add(async () => { seen.push(name); await wait(1); }, options);
    await within(Promise.all([add('first'), add('a'), add('b'), add('c')]));
    return seen.join() === 'first,a,b,c';
  },
  async higher_priority_first() {
    const queue = new Queue();
    const seen = [];
    const add = (name, priority) => queue.add(async () => { seen.push(name); await wait(1); }, { priority });
    await within(Promise.all([add('first', 0), add('low', -1), add('x', 5), add('mid', 0), add('y', 5), add('top', 9)]));
    return seen.join() === 'first,top,x,y,mid,low';
  },
};

(async () => {
  for (const [name, check] of Object.entries(checks)) {
    let good = false;
    try { good = await check(); } catch { good = false; }
    console.log('CHECK', name, good ? 'ok' : 'fail');
  }
  process.exit(0);
})();
