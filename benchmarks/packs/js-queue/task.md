`queue.js` runs jobs (async functions) with a limited number at the same time. We see these problems:

1. After a job fails for good, the queue gets slower and at some point stops starting jobs.
2. `retries: 2` should mean: one first try and up to two more. It tries only twice in all.
3. A job that throws right away, without returning a promise, breaks the whole queue. It must count as a failed try like any other.
4. `onIdle()` resolves too early: while jobs are still running. It must resolve when nothing is running and nothing is waiting. When the queue is already idle, it must resolve at once. Failed jobs must not make `onIdle()` fail.
5. Jobs with a higher `priority` must start first (default 0). Jobs with the same priority start in the order in which they were added. Right now, equal ones start in the wrong order.

`add()` returns a promise with the result of its job, or rejects with the error of the last try. Fix `queue.js`; keep how it is used. `node test.js` runs our tests.
