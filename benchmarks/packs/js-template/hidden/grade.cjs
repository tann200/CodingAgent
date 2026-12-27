const fs = require('node:fs');
const { spawnSync } = require('node:child_process');
let render = () => { throw new Error('missing'); };
try { ({ render } = require('./template.js')); } catch { /* every check fails */ }

const is = (template, data, wanted) => render(template, data) === wanted;
const throwsWith = (template, word) => {
  if (render('a', {}) !== 'a') return false;
  try { render(template, { a: [1], b: true }); } catch (error) { return error instanceof Error && error.message.includes(word); }
  return false;
};
const checks = {
  values: () => is('{{a}}-{{ a }}-{{b.c.d}}', { a: 1, b: { c: { d: 'x' } } }, '1-1-x'),
  escapes: () => is('{{a}}|{{{a}}}', { a: `<b a="1">'&</b>` }, `&lt;b a=&quot;1&quot;&gt;&#39;&amp;&lt;/b&gt;|<b a="1">'&</b>`),
  missing: () => is('[{{a}}{{b.c.d}}{{n}}{{n.x}}]', { n: null }, '[]'),
  zero_and_false: () => is('{{a}} {{b}}', { a: 0, b: false }, '0 false'),
  if_and_else: () => is('{{#if a}}yes{{else}}no{{/if}}{{#if b}}yes{{else}}no{{/if}}{{#if b}}x{{/if}}', { a: 'x' }, 'yesno'),
  what_counts_as_no: () => ['', 0, false, null, []].every((a) => is('{{#if a}}yes{{else}}no{{/if}}', { a }, 'no')) && is('{{#if a}}yes{{/if}}', { a: [0] }, 'yes'),
  each: () => is('{{#each l}}{{@index}}={{this}};{{/each}}{{#each m}}x{{/each}}', { l: ['a', 0, '<'] }, '0=a;1=0;2=&lt;;'),
  around_the_item: () => is('{{#each l}}{{name}}{{shop}} {{/each}}', { name: 'N', shop: 'S', l: [{ name: 'a' }, { name: '' }, {}] }, 'aS S NS '),
  nested_same_kind: () => is('{{#each r}}[{{#each c}}{{this}}{{@index}}{{/each}}]{{@index}}{{/each}}', { r: [{ c: ['a', 'b'] }, { c: [] }] }, '[a0b1]0[]1')
    && is('{{#if a}}{{#if b}}1{{else}}2{{/if}}{{else}}3{{/if}}', { a: 1 }, '2'),
  mixed: () => is('{{#each l}}{{#if ok}}{{n}}{{else}}-{{/if}}{{/each}}', { l: [{ ok: true, n: 1 }, { n: 2 }] }, '1-'),
  values_are_no_templates: () => is('{{a}}{{{a}}}{{b}}', { a: '{{b}}', b: '$& $1' }, '{{b}}{{b}}$&amp; $1'),
  errors: () => throwsWith('{{#if b}}x', 'if') && throwsWith('{{#each a}}x', 'each') && throwsWith('x{{/each}}', 'each'),
  own_tests: () => fs.existsSync('test.js') && fs.readFileSync('test.js', 'utf8').includes('render') && spawnSync(process.execPath, ['test.js']).status === 0,
};
for (const [name, check] of Object.entries(checks)) {
  let good = false;
  try { good = check(); } catch { good = false; }
  console.log('CHECK', name, good ? 'ok' : 'fail');
}
