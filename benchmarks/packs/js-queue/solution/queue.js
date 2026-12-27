class Queue {
  constructor({ concurrency = 1, retries = 0 } = {}) {
    this.concurrency = concurrency;
    this.retries = retries;
    this.running = 0;
    this.waiting = [];
    this.idle = [];
  }

  add(job, { priority = 0 } = {}) {
    return new Promise((resolve, reject) => {
      const entry = { job, priority, resolve, reject, tries: 0 };
      const at = this.waiting.findIndex((other) => other.priority < priority);
      if (at < 0) this.waiting.push(entry);
      else this.waiting.splice(at, 0, entry);
      this._next();
    });
  }

  onIdle() {
    return new Promise((resolve) => {
      if (this.running === 0 && this.waiting.length === 0) resolve();
      else this.idle.push(resolve);
    });
  }

  _next() {
    while (this.running < this.concurrency && this.waiting.length > 0) {
      const entry = this.waiting.shift();
      this.running += 1;
      this._run(entry);
    }
    if (this.running === 0 && this.waiting.length === 0) {
      this.idle.forEach((resolve) => resolve());
      this.idle = [];
    }
  }

  _run(entry) {
    new Promise((resolve) => resolve(entry.job())).then(
      (value) => {
        this.running -= 1;
        entry.resolve(value);
        this._next();
      },
      (error) => {
        entry.tries += 1;
        if (entry.tries <= this.retries) {
          this._run(entry);
        } else {
          this.running -= 1;
          entry.reject(error);
          this._next();
        }
      },
    );
  }
}

module.exports = { Queue };
