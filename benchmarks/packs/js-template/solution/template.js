const TAG = /\{\{\{\s*([^{}]+?)\s*\}\}\}|\{\{\s*([^{}]+?)\s*\}\}/g;
const ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

function parse(template) {
  const root = { body: [] };
  const open = [root];
  let last = 0;
  const add = (node) => {
    const top = open[open.length - 1];
    (top.inElse ? top.other : top.body).push(node);
  };
  for (const match of template.matchAll(TAG)) {
    add({ text: template.slice(last, match.index) });
    last = match.index + match[0].length;
    const word = match[1] ?? match[2];
    const block = /^#(if|each)\s+(.+)$/.exec(word);
    const top = open[open.length - 1];
    if (match[1] !== undefined) add({ path: word, raw: true });
    else if (block) {
      const node = { kind: block[1], path: block[2], body: [], other: [], inElse: false };
      add(node);
      open.push(node);
    } else if (word === 'else' && top.kind === 'if') top.inElse = true;
    else if (word.startsWith('/')) {
      if (top.kind !== word.slice(1)) throw new Error(`unexpected end of ${word.slice(1)}`);
      open.pop();
    } else add({ path: word });
  }
  add({ text: template.slice(last) });
  if (open.length > 1) throw new Error(`${open[open.length - 1].kind} is not closed`);
  return root.body;
}

const has = (value, key) => value !== null && value !== undefined && Object.prototype.hasOwnProperty.call(Object(value), key);

function look(path, scopes) {
  if (path === '@index') return scopes[scopes.length - 1].index;
  const keys = path.split('.');
  let value;
  if (keys[0] === 'this') value = scopes[scopes.length - 1].value;
  else {
    const scope = [...scopes].reverse().find((one) => has(one.value, keys[0]));
    value = scope && scope.value[keys[0]];
  }
  for (const key of keys.slice(1)) value = has(value, key) ? value[key] : undefined;
  return value;
}

function write(nodes, scopes) {
  return nodes.map((node) => {
    if (node.text !== undefined) return node.text;
    const value = look(node.path, scopes);
    if (node.kind === 'if') return write((Array.isArray(value) ? value.length : value) ? node.body : node.other, scopes);
    if (node.kind === 'each') {
      return (Array.isArray(value) ? value : []).map((item, index) => write(node.body, [...scopes, { value: item, index }])).join('');
    }
    const text = value === null || value === undefined ? '' : String(value);
    return node.raw ? text : text.replace(/[&<>"']/g, (sign) => ESCAPES[sign]);
  }).join('');
}

const render = (template, data) => write(parse(template), [{ value: data }]);

module.exports = { render };
