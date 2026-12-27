const assert = require('node:assert');
const { render } = require('./template.js');

assert.strictEqual(render('Hi {{ name }}', { name: 'A&B' }), 'Hi A&amp;B');
console.log('ok');
