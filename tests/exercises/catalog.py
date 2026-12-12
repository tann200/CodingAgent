"""Small dependency-free polyglot tasks, identical for CLI and TUI."""

from dataclasses import dataclass
import sys


@dataclass(frozen=True)
class Exercise:
    id: str
    stack: str
    request: str
    files: dict[str, str]
    solutions: dict[str, str]
    verify: tuple[tuple[str, ...], ...]
    tools: tuple[str, ...] = ()

    @property
    def prompt(self) -> str:
        commands = "; ".join(" ".join(cmd) for cmd in self.verify)
        return (
            self.request + "\nRead the source and tests first. Modify only: "
            + ", ".join(self.solutions)
            + ". Do not modify tests or configuration or install dependencies. "
            + f"Verify with: {commands}"
        )


EXERCISES = (
    Exercise(
        "python-greeting", "python",
        'Fix greet(name) to return "Hello, <name>!" instead of Goodbye.',
        {
            "greeter.py": 'def greet(name):\n    return f"Goodbye, {name}!"\n',
            "test_greeter.py": (
                "from greeter import greet\n"
                "def test_greet():\n"
                '    assert greet("World") == "Hello, World!"\n'
                '    assert greet("Ada") == "Hello, Ada!"\n'
            ),
        },
        {"greeter.py": 'def greet(name):\n    return f"Hello, {name}!"\n'},
        ((sys.executable, "-m", "pytest", "-q"),),
    ),
    Exercise(
        "python-invoice", "python",
        "Fix the multi-file billing calculation: subtotal must multiply each "
        "price by qty (default 1); invoice must apply tax_rate to subtotal.",
        {
            "pricing.py": "def subtotal(items):\n    return sum(i['price'] for i in items)\n",
            "invoice.py": (
                "from pricing import subtotal\n"
                "def invoice(items, tax_rate=0):\n"
                "    return round(subtotal(items) + tax_rate, 2)\n"
            ),
            "test_invoice.py": (
                "from pricing import subtotal\nfrom invoice import invoice\n"
                "def test_invoice():\n"
                "    items = [{'price': 10, 'qty': 2}, {'price': 5}]\n"
                "    assert subtotal(items) == 25\n"
                "    assert invoice(items, .2) == 30\n"
                "    assert invoice([], .2) == 0\n"
                "    assert invoice([{'price': 5, 'qty': 0}]) == 0\n"
            ),
        },
        {
            "pricing.py": "def subtotal(items):\n    return sum(i['price'] * i.get('qty', 1) for i in items)\n",
            "invoice.py": (
                "from pricing import subtotal\n"
                "def invoice(items, tax_rate=0):\n"
                "    return round(subtotal(items) * (1 + tax_rate), 2)\n"
            ),
        },
        ((sys.executable, "-m", "pytest", "-q"),),
    ),
    Exercise(
        "node-pagination", "javascript",
        "Fix page(items, number, size): page numbers start at 1; return the "
        "requested page without mutating input. Return [] past the last page.",
        {
            "page.cjs": "exports.page = (items, number, size) => items.splice(number * size, size);\n",
            "test.cjs": (
                "const assert = require('node:assert/strict');\n"
                "const {page} = require('./page.cjs');\n"
                "const items = [1,2,3,4,5];\n"
                "assert.deepEqual(page(items,1,2), [1,2]);\n"
                "assert.deepEqual(page(items,3,2), [5]);\n"
                "assert.deepEqual(page(items,4,2), []);\n"
                "assert.deepEqual(items,[1,2,3,4,5]);\n"
            ),
        },
        {"page.cjs": "exports.page = (items, number, size) => items.slice((number-1)*size, number*size);\n"},
        (("node", "test.cjs"),), ("node",),
    ),
    Exercise(
        "node-async", "javascript",
        "Fix load(ids, fetcher) to await all asynchronous fetches and preserve "
        "input order even when fetches finish out of order. Propagate rejection.",
        {
            "load.cjs": "exports.load = async (ids, fetcher) => ids.map(fetcher);\n",
            "test.cjs": (
                "const assert = require('node:assert/strict');\n"
                "const {load} = require('./load.cjs');\n"
                "(async () => {\n"
                " assert.deepEqual(await load([3,1,2], n => new Promise(r => "
                "setTimeout(() => r(n*2), n))), [6,2,4]);\n"
                " assert.deepEqual(await load([], async n => n), []);\n"
                " await assert.rejects(load([1], async () => {throw Error('bad')}), /bad/);\n"
                "})().catch(() => {process.exitCode = 1;});\n"
            ),
        },
        {"load.cjs": "exports.load = async (ids, fetcher) => Promise.all(ids.map(fetcher));\n"},
        (("node", "--unhandled-rejections=strict", "test.cjs"),), ("node",),
    ),
    Exercise(
        "typescript-total", "typescript",
        "Fix total(items) to multiply price by qty, treating an omitted qty as "
        "1 but preserving qty=0. Keep strict TypeScript compilation passing.",
        {
            "total.ts": (
                "export type Item = { price: number; qty?: number };\n"
                "export function total(items: Item[]): number {\n"
                " return items.reduce((sum, i) => sum + i.price * (i.qty || 1), 0);\n}\n"
            ),
            "tsconfig.json": '{"compilerOptions":{"strict":true,"target":"ES2020","module":"commonjs","outDir":"build"},"include":["total.ts"]}\n',
            "test.cjs": (
                "const assert = require('node:assert/strict');\n"
                "const {total} = require('./build/total.js');\n"
                "assert.equal(total([{price:10,qty:0},{price:2,qty:3},{price:4}]),10);\n"
                "assert.equal(total([]),0);\n"
            ),
        },
        {"total.ts": (
            "export type Item = { price: number; qty?: number };\n"
            "export function total(items: Item[]): number {\n"
            " return items.reduce((sum, i) => sum + i.price * (i.qty ?? 1), 0);\n}\n"
        )},
        (("tsc", "-p", "tsconfig.json"), ("node", "test.cjs")), ("node", "tsc"),
    ),
    Exercise(
        "go-normalize", "go",
        "Fix Normalize in package exercise to trim surrounding whitespace, "
        "lowercase words and join all whitespace-separated fields with one "
        "hyphen. Empty or whitespace-only input returns an empty string.",
        {
            "go.mod": "module exercise\n\ngo 1.20\n",
            "normalize.go": (
                'package exercise\nimport "strings"\n'
                'func Normalize(s string) string { return strings.ToLower(s) }\n'
            ),
            "normalize_test.go": (
                "package exercise\nimport \"testing\"\n"
                "func TestNormalize(t *testing.T) {\n"
                ' for input, want := range map[string]string{"  Hello\\tWORLD  ":"hello-world", "":"", " \\n ":""} {\n'
                '  if got := Normalize(input); got != want { t.Errorf("got %q want %q", got, want) }\n }\n}\n'
            ),
        },
        {"normalize.go": (
            'package exercise\nimport "strings"\n'
            'func Normalize(s string) string { return strings.Join(strings.Fields(strings.ToLower(s)), "-") }\n'
        )},
        (("go", "test", "./..."),), ("go",),
    ),
)
