# CodingAgent

A coding agent for your terminal that is made for **local models**, such as a 35B model on your own computer. It also
works with services like OpenAI, Anthropic, Gemini, Groq and OpenRouter.

Small models say "done" too early, get lost in big tasks and read too much. CodingAgent helps with that: it runs the tests
itself, has every change reviewed, splits big tasks, keeps the context small and shows what was really done.

> Early version. Use it on a Git branch and look at the changes before you keep them.

## Install

One line, no admin rights. It also gets [uv](https://docs.astral.sh/uv/) if you do not have it, and uv brings the right Python.

Windows, in PowerShell:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/tann200/CodingAgent/main/install.ps1 | iex"
```

macOS and Linux:

```bash
curl -LsSf https://raw.githubusercontent.com/tann200/CodingAgent/main/install.sh | sh
```

To update: `codingagent upgrade`. To remove: `uv tool uninstall codingagent`.

Once a day the start page asks github.com for the number of the newest release, and sends nothing else. `"update_check": false` in your `config.json` switches it off.

## Start

```bash
cd my-project
codingagent
```

From a copy of this repo it also starts without an installation. The first start prepares everything:

| | |
|---|---|
| Windows | Double-click `start-codingagent.cmd`. In a terminal, run it from the folder of your project. |
| Linux | `scripts/start_linux.sh` |
| macOS | `scripts/start_macos.sh` |

Then:

1. Press `F2` to choose a model. A server on this computer is found alone; "Add a server" connects any other one with the
   OpenAI protocol (llama.cpp, vLLM, LM Studio, Ollama, LiteLLM ...), and services on the internet ask for a key.
2. Type what you want done, and press `Enter`.
3. `Shift+Tab` changes between build and plan; in plan mode nothing is changed. `/help` lists the commands.

Without the window, such as in a script:

```bash
codingagent --task "Fix the parser" --workdir /path/to/project
```

Every run also leaves a journal. `codingagent trace` prints it step by step — also for a run that was stopped at the time limit:

```bash
codingagent trace            # the newest run; --help for the filters
```

It works on Windows, macOS and Linux, and needs no special terminal or font.

## More

| | |
|---|---|
| [Guide](docs/GUIDE.md) | All commands, keys, settings and safety rules |
| [Architecture](ARCHITECTURE.md) | How it is built |
| [Tasklist](docs/TASKLIST.md) | What is planned, and what is known not to work |
| [Contributing](CONTRIBUTING.md) | How a change gets into `main` |
| [Security](SECURITY.md) | What is protected, and how to report a problem |

## License

[Apache 2.0](LICENSE). What you send in with a pull request comes under the same license.

## Develop

```bash
git clone https://github.com/tann200/CodingAgent && cd CodingAgent
python -m pip install -e '.[dev]'    # Python 3.11 or newer
pre-commit install                   # the quick checks before each commit
python scripts/gates.py              # style, types and all tests, without a real model
```

GitHub runs the same checks for each pull request on Linux and Windows, the window also on macOS, and scans all commits for secrets with gitleaks.
