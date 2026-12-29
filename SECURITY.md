# Security

**Report a problem in private:** on GitHub, *Security → Report a vulnerability*. Please do not open an issue for it.
Only the newest version gets fixes.

CodingAgent runs commands that a model writes. What protects you, and what does not, is in the
[guide](docs/GUIDE.md#safety-and-execution-boundaries). In short:

- Shell commands need your approval, unless you turn that off. Windows has no sandbox of its own, so work only on projects
  that you trust.
- Text from a project, a web page or a tool is not trusted, but no filter against hidden instructions is perfect.
- API keys belong into the settings or environment variables, never into a project.
