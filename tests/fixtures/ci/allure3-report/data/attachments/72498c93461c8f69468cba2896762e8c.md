# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: a.spec.ts >> Checkout >> total is right
- Location: tests/a.spec.ts:3:3

# Error details

```
Error: expect(received).toBe(expected) // Object.is equality

Expected: 42
Received: 41.5
```

# Test source

```ts
  1  | import { test, expect } from '@playwright/test';
  2  | test.describe('Checkout', () => {
> 3  |   test('total is right', async ({}, info) => { await info.attach('server log', {body:'GET /price\nERROR price service answered 500', contentType:'text/plain'}); await test.step('sum', async()=>{ expect(41.5).toBe(42); }); });
     |                                                                                                                                                                                                                 ^ Error: expect(received).toBe(expected) // Object.is equality
  4  |   test('total with discount', async () => { expect(17.25).toBe(18); });
  5  |   test('login works', async () => { throw new Error('connect ECONNREFUSED 10.0.0.5:8443'); });
  6  |   test('unstable one', async ({}, info) => { expect(info.retry).toBe(1); });
  7  |   test('ok', async () => {});
  8  |   test.skip('later', async () => {});
  9  | });
  10 | test.describe('Account', () => {
  11 |   test('address is saved', async () => { throw new Error('connect ECONNREFUSED 10.0.0.7:8443'); });
  12 | });
  13 | 
```