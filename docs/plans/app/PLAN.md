# An app for CodingAgent: browser and desktop

2026-12-31. Tickets APP-1 to APP-9 in the [task list](../../TASKLIST.md). Nothing here is built yet.

## Decision

We do not write an app from zero, and we do not take the app of another agent apart. CodingAgent learns to speak
**ACP** (Agent Client Protocol), an open standard between an agent and its window. Then apps and editors that exist can be
its window: Panda, ACP UI, AionUi, Zed, the IDEs of JetBrains, VS Code with an extension. Our own app is a copy of one of
them with our name and our extra parts, and only when the unchanged one has shown what is missing.

The terminal window stays as it is. It does not go through ACP.

## What was compared (source read 2026-12-31, not run)

| Project | License | Size, last change | Made with | For us |
|---|---|---|---|---|
| [Panda](https://github.com/lukaisluka/Panda) 0.2.0 | Apache-2.0, like ours | 17,000 lines, 2026-09-09 | React, Tauri; web, Windows, macOS | **First choice.** Made for "your agent speaks ACP, Panda is its UI": diffs, approvals, plan, context, sessions, questions. Says it has no telemetry and no server part |
| [ACP UI](https://github.com/formulahendry/acp-ui) 0.1.16 | MIT | 8,600 lines, 2026-05-25 | Vue, Tauri; all systems, phones | Second choice, for a phone. Shows fewer kinds of messages; no diffs found in the source |
| [AionUi](https://github.com/iOfficeAI/AionUi) 2.2.2 | Apache-2.0 | 162,000 lines, 2026-11-05 | Electron; desktop and web | Good to use as it is. Too large to keep as our copy |
| OpenCode app 1.19.6 | MIT | large, active | Solid | Tied to the server of OpenCode: we would have to imitate that server |
| [Toad](https://github.com/batrachianai/toad) | AGPL-3.0 | 21,000 lines, 2026-05-26 | Textual | A terminal window. The license does not fit a copy in an Apache project |
| AG-UI with CopilotKit | MIT | active | React parts | For a chat inside an own web page. No editors, and we would build the window ourselves |

**Risk of Panda:** young, version 0.2, no change since September in the copy that was read, and its installers are not signed. That is why APP-1 to
APP-5 depend on the standard only. If Panda stops, another app takes its place without a change in CodingAgent.

## Rules for all tickets

- ACP version 1, with the official Python package `agent-client-protocol` (Apache-2.0, needs only pydantic, which we have). An optional extra: `pip install codingagent[app]`.
- The code is in `src/acp_server/`. `src/core` does not import it. It uses the event bus and the approval gate that exist, and `Orchestrator.execute_tool()` stays the only way to a tool.
- **One process is one project.** Turbo, the approvals of a session, the settings of a project and the provider are kept once for the whole process. Two projects in one process would share a yes.
- What the app sends is data of a user, but not proof: the folder, the MCP servers and the mode in a request never widen a right by themselves.
- No answer, a closed app or a broken connection is a no.

## APP-1 — `codingagent acp`: talk

Size M. **Do:** the handshake, a new session, a prompt, stop; answers and thoughts as they come, over stdin and stdout. A folder that is not trusted yet is asked about first, with the words of the
terminal window; without a yes the settings, hooks and packs of the project stay off.

**Traps:** stdout carries only the protocol: about 70 `print` calls exist in `src/core` and `src/tools`, and one of them breaks the connection, so stdout is moved to stderr before anything is imported. On Windows no
conversion of line ends, UTF-8. A second session in another folder is refused with a clear sentence (APP-3 lifts it). MCP servers in the request are not started: they are programs.

**Done when:** a client from the Python package starts it as a program, asks twice and stops once, against the scripted server, on Windows, Linux and macOS. A `print` in a tool does not break it.

## APP-2 — Tools, changes and approvals

Size M. After APP-1. **Do:** each tool call with its state, a change as a diff, the output of a command shortened like in the terminal. A question offers: once, for this session (with what it covers), no.
Turbo and plan mode are modes of the session.

**Traps:** the app can remember "always" by itself: the gate still decides each call, and its digest has to fit the answer. A late answer to an old question is a no. Secrets are removed before anything leaves the process. Turbo is switched on only by the user, never
by a value in the request for a new session.

**Done when:** yes, session, no, closed app and timeout each have a test; after a no the file is equal byte for byte.

## APP-3 — Sessions, models, context

Size M. After APP-2. **Do:** list, open again, continue, rename and delete sessions, the same ones as in the terminal. Model and reasoning as options (only what is set up), our commands, the to-do list, the context with its size. A session
of another project gets its own process.

**Done when:** a session begun in the terminal goes on in the app and the other way round. Two projects at once: turbo in one changes nothing in the other.

## APP-4 — What only CodingAgent has

Size S. After APP-2. **Do:** the questions of the agent as a form, and as plain choices for apps without forms. The receipt (changed, checked, not run, not finished) as short text at the end, and as data next to it
for our own app. Unfinished work and undo as commands.

**Done when:** a run with a failing check says "Not finished" in an app that knows nothing about us.

## APP-5 — Proof with real apps

Size S. After APP-4. **Do:** a contract test with recorded messages in CI, a page in the guide for Panda, Zed and JetBrains with the lines to paste, and the task of the [comparison](../../analysis/2026-12-30-tui-map-and-comparison.md)
done by hand in Panda on Windows and in Zed.

**Then the owner tries it and decides: is an app that exists enough, or do we make our own?** APP-6 to APP-8 start only after that.

## APP-6 — `codingagent web`: the browser

Size M. After the decision. **Do:** one command starts CodingAgent, gives out the built pages from this computer and opens the browser. No Node.js for the user, nothing from the internet.

**Traps:** any page in the browser can try to reach a port on this computer, and behind it is an agent that runs commands. So: only 127.0.0.1, a new secret for each start that is not in a log, a check of `Origin` and `Host`, one window at a time. Another
computer or a phone only through a tunnel of the user (SSH, Tailscale): no option to open it to the network.

**Done when:** a request without the secret, with a foreign `Origin` or with another `Host` is refused, each with a test.

## APP-7 — Our app: the copy

Size M. After APP-6. **Do:** an own repository `codingagent-app` from a fixed commit, with license and notice kept and the list of our changes. Our name and our pictures: the panda is theirs. The connection to CodingAgent is there at the start,
nothing to fill in. New: the receipt as a card, the list of unfinished work, turbo clearly visible.

**Traps:** changes that others can use go back to the project, so that the copy stays small. Packages are pinned and checked for known holes.

**Done when:** the first start on a clean Windows shows the welcome, finds the local server and answers, without a file to edit.

## APP-8 — The desktop app

Size L. After APP-7. **Do:** installers for Windows and macOS, a package for Linux. CodingAgent is found or installed by the way that TUI-19 makes. Closing the window ends the agent and what it started.

**Open, for the owner:** without a paid certificate Windows and macOS warn at the first start.

## APP-9 — In the list of agents

Size S. After APP-5, needs TUI-19. **Do:** an entry in the ACP registry, so that Zed and JetBrains offer CodingAgent by name.

## Not now

Accounts, a cloud, own phone apps, several users, a second editor. The browser of a phone is enough for a look, through a tunnel.
