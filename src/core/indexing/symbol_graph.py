from __future__ import annotations
import ast
import hashlib
import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime

from src.tools.tools_config import get_context_dir_name

logger = logging.getLogger(__name__)

try:
    from src.core.io_utils import atomic_write_json as _atomic_write_json
except Exception:
    _atomic_write_json = None  # type: ignore[assignment]

# ---------------------------------------------------------------------------
# Multi-language regex patterns (#36)
# Each entry maps suffix → {"function": pattern, "class": pattern}
# Capture group 1 must be the symbol name.
# ---------------------------------------------------------------------------
_LANG_PATTERNS: Dict[str, Dict[str, re.Pattern]] = {
    # JavaScript / TypeScript
    ".js": {
        "function": re.compile(
            r"(?:^|\s)(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\(",
            re.MULTILINE,
        ),
        "class": re.compile(
            r"(?:^|\s)(?:export\s+)?class\s+([A-Za-z_$][A-Za-z0-9_$]*)",
            re.MULTILINE,
        ),
    },
    ".ts": {
        "function": re.compile(
            r"(?:^|\s)(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*[<(]",
            re.MULTILINE,
        ),
        "class": re.compile(
            r"(?:^|\s)(?:export\s+)?(?:abstract\s+)?class\s+([A-Za-z_$][A-Za-z0-9_$]*)",
            re.MULTILINE,
        ),
    },
    # Go
    ".go": {
        "function": re.compile(
            r"^func\s+(?:\([^)]+\)\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*\(", re.MULTILINE
        ),
        "class": re.compile(
            r"^type\s+([A-Za-z_][A-Za-z0-9_]*)\s+struct\b", re.MULTILINE
        ),
    },
    # Rust
    ".rs": {
        "function": re.compile(
            r"^(?:pub\s+)?(?:async\s+)?fn\s+([A-Za-z_][A-Za-z0-9_]*)\s*[<(]",
            re.MULTILINE,
        ),
        "class": re.compile(
            r"^(?:pub\s+)?struct\s+([A-Za-z_][A-Za-z0-9_]*)", re.MULTILINE
        ),
    },
    # Java
    ".java": {
        "function": re.compile(
            r"(?:public|protected|private|static|\s)+[\w<>\[\]]+\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(",
            re.MULTILINE,
        ),
        "class": re.compile(
            r"(?:public\s+|private\s+|protected\s+|abstract\s+|final\s+)*class\s+([A-Za-z_][A-Za-z0-9_]*)",
            re.MULTILINE,
        ),
    },
}
# .tsx and .jsx share the same patterns as .ts and .js respectively.
_LANG_PATTERNS[".tsx"] = _LANG_PATTERNS[".ts"]
_LANG_PATTERNS[".jsx"] = _LANG_PATTERNS[".js"]

# All supported suffixes (Python handled separately via AST)
_SUPPORTED_SUFFIXES = {".py"} | set(_LANG_PATTERNS.keys())

_SKIP_DIRS = {
    ".codingAgent",
    ".agent-context",
    "__pycache__",
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    "build",
}


class SymbolGraph:
    """Graph-based code symbol index with incremental updates."""

    def __init__(self, workdir: Optional[str] = None, *, repository_index: bool = False):
        self.workdir = Path(workdir or ".").resolve()
        ctx = self.workdir / get_context_dir_name()
        self.graph_path = ctx / "symbol_graph.json"
        if repository_index:
            self._load_repository_index(ctx / "repo_index.json")
        else:
            self._load_graph()

    def _load_repository_index(self, path: Path) -> None:
        """Project the latest atomic index snapshot into nodes and import edges."""
        from src.core.io_utils import is_private_mode
        from src.tools._workspace_guard import check_file_safety

        self._init_empty()
        if (
            is_private_mode()
            or not path.is_file()
            or not path.resolve().is_relative_to(self.workdir)
            or check_file_safety(path, workdir=self.workdir)
        ):
            return
        with path.open(encoding="utf-8") as stream:
            index = json.load(stream)
        for entry in index["files"]:
            rel = entry["path"]
            if Path(rel).is_absolute() or ".." in Path(rel).parts:
                continue
            imports = entry.get("imports") or []
            self.nodes[rel] = {"symbols": {"classes": [], "functions": [], "imports": imports}}
            self.edges.extend({"from": rel, "to": imp, "type": "imports"} for imp in imports)
        for symbol in index["symbols"]:
            node = self.nodes.get(symbol["file_path"])
            kind = symbol["symbol_type"]
            if node and kind in ("class", "struct", "impl", "interface", "trait", "enum", "function", "method"):
                group = "functions" if kind in ("function", "method") else "classes"
                node["symbols"][group].append({
                    "name": symbol["symbol_name"], "line": symbol.get("start_line"),
                })

    def _load_graph(self):
        """Load existing symbol graph or create new."""
        if self.graph_path.exists():
            try:
                with open(self.graph_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.nodes = data.get("nodes", {})
                    self.edges = data.get("edges", [])
                    self.file_hashes = data.get("file_hashes", {})
            except Exception:
                self._init_empty()
        else:
            self._init_empty()

    def _init_empty(self):
        """Initialize empty graph."""
        self.nodes = {}
        self.edges = []
        self.file_hashes = {}

    def _save_graph(self):
        """Persist graph to disk."""
        self.graph_path.parent.mkdir(parents=True, exist_ok=True)

        payload = {
            "nodes": self.nodes,
            "edges": self.edges,
            "file_hashes": self.file_hashes,
            "updated_at": datetime.now().isoformat(),
        }

        try:
            if _atomic_write_json is not None:
                if not _atomic_write_json(self.graph_path, payload, logger=logger):
                    logger.warning(
                        "symbol_graph: failed to write graph to %s", self.graph_path
                    )
            else:
                self.graph_path.write_text(
                    json.dumps(payload, indent=2), encoding="utf-8"
                )
        except Exception:
            logger.exception(
                "symbol_graph: failed to save graph %s", self.graph_path
            )

    def _get_file_hash(self, path: Path) -> str:
        """Get hash of file content."""
        if not path.exists():
            return ""
        return hashlib.sha256(path.read_bytes()).hexdigest()

    @staticmethod
    def _strip_comments(source: str, suffix: str) -> str:
        """Strip comments from source before regex matching to avoid false positives.

        Removes single-line (``// ...``) and block (``/* ... */``) comments for
        C-family languages.  String literals that happen to contain comment-like
        patterns are not perfectly protected, but the vast majority of
        false-positive symbols (e.g. commented-out function definitions) are
        eliminated.
        """
        if suffix in {".js", ".ts", ".tsx", ".jsx", ".go", ".java", ".rs"}:
            # Strip block comments /* ... */ — replace with same number of
            # newlines so that line numbers for subsequent symbols are preserved.
            source = re.sub(
                r"/\*.*?\*/",
                lambda m: "\n" * m.group(0).count("\n"),
                source,
                flags=re.DOTALL,
            )
            # Strip single-line comments // ... (replace with blank; newline kept
            # by the pattern boundary [^\n]*)
            source = re.sub(r"//[^\n]*", "", source)
        elif suffix in {".py"}:
            # Python uses AST — no stripping needed
            pass
        return source

    def _parse_file_regex(self, path: Path) -> Dict[str, Any]:
        """Extract symbols from non-Python files using language-specific regex patterns.

        Comments are stripped before matching (RA-2 fix) so that commented-out
        function/class definitions and signatures inside doc-strings do not produce
        false-positive symbols.
        """
        patterns = _LANG_PATTERNS.get(path.suffix)
        if not patterns:
            return {"classes": [], "functions": [], "imports": [], "docstring": ""}
        try:
            raw_source = path.read_text(encoding="utf-8", errors="ignore")
            # Strip comments before regex matching to avoid false positives on
            # commented-out definitions (RA-2).  _strip_comments preserves
            # newlines so line numbers in the stripped text match the original.
            source = self._strip_comments(raw_source, path.suffix)
            functions: list[dict] = [
                {
                    "name": m.group(1),
                    "line": source[: m.start()].count("\n") + 1,
                    "args": [],
                    "docstring": "",
                }
                for m in patterns["function"].finditer(source)
            ]
            classes: list[dict] = [
                {
                    "name": m.group(1),
                    "line": source[: m.start()].count("\n") + 1,
                    "bases": [],
                    "methods": [],
                    "docstring": "",
                }
                for m in patterns["class"].finditer(source)
            ]
            return {
                "classes": classes,
                "functions": functions,
                "imports": [],
                "docstring": "",
            }
        except Exception as e:
            logger.warning("Failed to parse %s: %s", path, e)
            return {"classes": [], "functions": [], "imports": [], "docstring": ""}

    def _parse_file(self, path: Path) -> Dict[str, Any]:
        """Extract symbols from Python file using AST."""
        try:
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source)

            symbols: dict[str, Any] = {
                "classes": [],
                "functions": [],
                "imports": [],
                "docstring": ast.get_docstring(tree) or "",
            }

            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    symbols["classes"].append(
                        {
                            "name": node.name,
                            "line": node.lineno,
                            "bases": [
                                b.attr
                                if isinstance(b, ast.Attribute)
                                else (b.id if isinstance(b, ast.Name) else str(b))
                                for b in node.bases
                            ],
                            "methods": [
                                n.name
                                for n in node.body
                                if isinstance(
                                    n, (ast.FunctionDef, ast.AsyncFunctionDef)
                                )
                            ],
                            "docstring": ast.get_docstring(node) or "",
                        }
                    )
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    symbols["functions"].append(
                        {
                            "name": node.name,
                            "line": node.lineno,
                            "args": [a.arg for a in node.args.args],
                            "docstring": ast.get_docstring(node) or "",
                        }
                    )
                elif isinstance(node, (ast.Import, ast.ImportFrom)):
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            symbols["imports"].append(alias.name)
                    elif node.module:
                        for alias in node.names:
                            symbols["imports"].append(
                                f"{node.module}.{alias.name}"
                                if alias.name
                                else node.module
                            )

            return symbols
        except Exception as e:
            logger.warning("Failed to parse %s: %s", path, e)
            return {"classes": [], "functions": [], "imports": [], "docstring": ""}

    def update_file(self, path: str, *, save: bool = True):
        """Update symbols for a single file."""
        p = Path(path)
        if not p.is_absolute():
            p = self.workdir / p
        p = p.resolve()
        if not p.exists() or p.suffix not in _SUPPORTED_SUFFIXES:
            return

        current_hash = self._get_file_hash(p)
        try:
            rel_path = p.relative_to(self.workdir.resolve()).as_posix()
        except ValueError:
            rel_path = p.as_posix()

        if self.file_hashes.get(rel_path) == current_hash or self.file_hashes.get(str(p)) == current_hash:
            logger.debug("File unchanged: %s", path)
            return

        logger.info("Updating symbol graph for: %s", path)
        symbols = (
            self._parse_file(p) if p.suffix == ".py" else self._parse_file_regex(p)
        )

        self.nodes[rel_path] = {
            "symbols": symbols,
            "updated_at": datetime.now().isoformat(),
        }
        self.file_hashes[rel_path] = current_hash

        self._update_edges(rel_path, symbols)
        if save:
            self._save_graph()

    def _update_edges(self, file_path: str, symbols: Dict):
        """Update import edges."""
        self.edges = [e for e in self.edges if e.get("from") != file_path]

        for imp in symbols.get("imports", []):
            self.edges.append({"from": file_path, "to": imp, "type": "imports"})

    def remove_file(self, path: str):
        """Remove file from graph."""
        full_p = Path(path)
        if not full_p.is_absolute():
            full_p = self.workdir / path
        full_p = full_p.resolve()
        try:
            rel_path = str(full_p.relative_to(self.workdir))
        except ValueError:
            rel_path = str(path)

        for k in (rel_path, str(full_p), str(path)):
            self.nodes.pop(k, None)
            self.file_hashes.pop(k, None)
        self.edges = [
            e for e in self.edges
            if e.get("from") not in (rel_path, str(full_p), str(path))
        ]
        self._save_graph()

    def find_calls(self, function_name: str) -> List[Dict]:
        """Find call sites where function_name is called.

        Searches file contents (text scan) for occurrences of `function_name(` to
        locate actual call sites, excluding function definitions.
        """
        results = []
        call_pattern = re.compile(r"\b" + re.escape(function_name) + r"\s*\(")
        # Pattern to match function definitions (def function_name(...)
        def_pattern = re.compile(
            r"^\s*(?:async\s+)?def\s+" + re.escape(function_name) + r"\s*\("
        )
        for file_path in self.nodes.keys():
            try:
                p = Path(file_path)
                if not p.is_absolute():
                    p = self.workdir / p
                if not p.exists():
                    continue
                text = p.read_text(encoding="utf-8", errors="ignore")
                for i, line in enumerate(text.splitlines(), start=1):
                    # Skip the function definition itself
                    if def_pattern.match(line):
                        continue
                    if call_pattern.search(line):
                        results.append(
                            {
                                "file": file_path,
                                "line": i,
                                "snippet": line.strip(),
                            }
                        )
            except Exception:
                continue
        return results

    def find_definitions(self, function_name: str) -> List[Dict]:
        """Find definition sites for a given function or class name."""
        results = []
        for file_path, data in self.nodes.items():
            for func in data.get("symbols", {}).get("functions", []):
                if func["name"] == function_name:
                    results.append({"file": file_path, "line": func["line"]})
            for cls in data.get("symbols", {}).get("classes", []):
                if cls["name"] == function_name:
                    results.append({"file": file_path, "line": cls["line"]})
        return results

    def find_tests_for_module(self, module_name: str) -> List[Dict]:
        """Find test files for a given module."""
        results = []
        test_patterns = ["test_", "_test.py", "tests/"]

        for file_path in self.nodes.keys():
            if any(p in file_path for p in test_patterns):
                if (
                    module_name in file_path
                    or module_name.replace(".py", "") in file_path
                ):
                    results.append({"file": file_path})

        return results

    def get_symbol_at_line(self, file_path: str, line: int) -> Optional[Dict]:
        """Get symbol at a specific line."""
        if file_path not in self.nodes:
            return None

        symbols = self.nodes[file_path].get("symbols", {})

        for cls in symbols.get("classes", []):
            if cls.get("line") == line:
                return {"type": "class", "name": cls["name"]}

        for func in symbols.get("functions", []):
            if func.get("line") == line:
                return {"type": "function", "name": func["name"]}

        return None

    def get_all_symbols(self) -> Dict[str, Any]:
        """Get all symbols in the project."""
        all_symbols = {}

        for file_path, data in self.nodes.items():
            for cls in data.get("symbols", {}).get("classes", []):
                all_symbols[cls["name"]] = {"type": "class", "file": file_path}
            for func in data.get("symbols", {}).get("functions", []):
                all_symbols[func["name"]] = {"type": "function", "file": file_path}

        return all_symbols

    def rank_important_files(self, top_n: int = 10, iterations: int = 12, damping: float = 0.85) -> List[Tuple[str, float]]:
        """Rank files in the symbol graph via power-iteration PageRank over import edges."""
        nodes = list(self.nodes.keys())
        if not nodes:
            return []
        node_set = set(nodes)
        # Resolve module import strings (e.g. "src.core.utils") to matching file nodes
        stem_map: Dict[str, str] = {}
        for rel in nodes:
            no_ext = rel.rsplit(".", 1)[0].replace("/", ".")
            stem_map[no_ext] = rel
            stem_map[Path(rel).stem] = rel

        out_links: Dict[str, List[str]] = {n: [] for n in nodes}
        for edge in self.edges:
            src = edge.get("from", "")
            dst_raw = str(edge.get("to", ""))
            if src not in node_set:
                continue
            dst = stem_map.get(dst_raw)
            if not dst and "." in dst_raw:
                dst = stem_map.get(dst_raw.rsplit(".", 1)[0])
            if dst and dst in node_set and dst != src:
                out_links[src].append(dst)

        n = len(nodes)
        scores = {node: 1.0 / n for node in nodes}
        base = (1.0 - damping) / n
        for _ in range(max(1, iterations)):
            next_scores = {node: base for node in nodes}
            dangling = sum(scores[node] for node in nodes if not out_links[node])
            dangling_share = damping * dangling / n
            for node in nodes:
                next_scores[node] += dangling_share
                targets = out_links[node]
                if targets:
                    share = damping * scores[node] / len(targets)
                    for tgt in targets:
                        next_scores[tgt] += share
            scores = next_scores

        ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
        return ranked[: max(1, int(top_n))]

    def get_call_graph_context(self, top_n: int = 8) -> str:
        """Render concise PageRank + symbol map summary for planning/retrieval."""
        ranked = self.rank_important_files(top_n=top_n)
        if not ranked:
            return ""
        lines: List[str] = []
        for rel, score in ranked:
            sym = (self.nodes.get(rel) or {}).get("symbols") or {}
            names = [c.get("name") for c in sym.get("classes", [])[:3] if c.get("name")]
            names.extend(f.get("name") for f in sym.get("functions", [])[:4] if f.get("name"))
            sig = f" [{', '.join(names)}]" if names else ""
            lines.append(f"- {rel} (centrality={score:.3f}){sig}")
        return "\n".join(lines)

    def rebuild_index(self, root_path: Optional[str] = None):
        """Full rebuild of the symbol index using walk_language_files and a single batch save."""
        from src.core.indexing.repo_indexer import walk_language_files

        root = Path(root_path) if root_path else self.workdir

        logger.info("Rebuilding symbol graph from %s", root)
        self._init_empty()

        language_files = walk_language_files(root)
        for path in language_files.values():
            if path.suffix in _SUPPORTED_SUFFIXES:
                self.update_file(str(path), save=False)

        self._save_graph()
        logger.info("Symbol graph rebuilt: %s files indexed", len(self.nodes))
