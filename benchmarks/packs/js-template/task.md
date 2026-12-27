Write `render(template, data)` in `template.js` (CommonJS, `module.exports = { render }`), a small text template engine without any package. `node test.js` has to run your tests; write them.

- `{{name}}` is replaced by the value. `{{user.address.city}}` follows the path. Spaces inside the braces do not matter: `{{ name }}`.
- Values are escaped for HTML: `&` `<` `>` `"` `'` become `&amp;` `&lt;` `&gt;` `&quot;` `&#39;`. `{{{name}}}` inserts the value without escaping.
- A missing value, `null` or `undefined` gives an empty text, also in the middle of a path. `0` and `false` are printed as `0` and `false`.
- `{{#if path}}...{{else}}...{{/if}}`: the `else` part is optional. An empty list, an empty text, `0`, `false` and missing values count as no.
- `{{#each path}}...{{/each}}` repeats its content for each item of a list. Inside, `{{this}}` is the item, `{{@index}}` its position starting with 0, and `{{name}}` looks first in the item and, if the item does not have it, in the data around it. A missing list gives nothing.
- Blocks can be nested, also the same kind in each other.
- A value that itself contains `{{...}}` is printed as it is and never evaluated.
- A block that is not closed, or a closing tag without its block, throws an `Error` whose message contains the name of the block (`if` or `each`).
