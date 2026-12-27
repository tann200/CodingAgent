const assert = require('node:assert');
const { createGame, step } = require('./game.js');

assert.deepStrictEqual(step(createGame({ width: 9, height: 9 }), 'up').snake[0], { x: 4, y: 3 });
console.log('ok');
