# ZAM · 0.4.0

The entry point selects the adapter. The core receives a scope, action, request, optional quote and request-local file handles. Only the adapter can deliver the result to Telegram. A directory containing only `.gitkeep` marks a planned component.

| Path | Responsibility |
| --- | --- |
| `adapters/heroku/module.py` | Owner checks, command registration, inline menus, replies and album downloads |
| `adapters/console.py` | Small HTTP demo without Telegram |
| `adapters/telegram_bot/`, `adapters/standalone/` | Future entry points, each with its own credentials |
| `zetta/core/` | Agent, context assembly and delivery. Task routing and owner checks live in router.py and permissions.py |
| `zetta/providers/local.py`, `server.py` | Loopback client and authenticated demo server |
| `zetta/providers/{base,openai_compatible,anthropic,google}.py` | Provider protocol and placeholders for future cloud adapters |
| `zetta/memory/store.py` | SQLite profiles, turns, text search, token counting |
| `zetta/storage/workspace.py` | Per-scope role and skill directories, request cleanup |
| `zetta/skills/registry.py` | Skill validation, discovery and pinned Markdown imports |
| `builtin_skills/<name>/SKILL.md` | Built-in instructions. Assets, scripts and references are reserved |
| `zetta/tools/runtime.py` | Tool allowlist, argument checks, budgets, subprocess lifecycle |
| `zetta/tools/documents/worker.py` | Text extraction and deterministic rendering |
| `tests/` | Unit and HTTP tests, optional Heroku loader smoke test |
| `docs/index.html` | Static GitHub Pages guide |

## Request lifecycle

1. Heroku calls an owner-only handler. The adapter scopes conversations by account, chat, topic and selected session. Profiles share roles and facts within the topic.
2. For a reply to a document, inspect up to nine nearby message IDs on each side. Keep only the matching chat, sender and album. Gaps beyond that window can cause incomplete albums.
3. Serialize runs within the same scope. Assemble active role, facts, summary, recent turns and current user input. Attach only a file manifest and selected skill description to the request.
4. The provider may request one permitted operation per round. File IDs only resolve within this run. The parser extracts text locally on first access, then returns slices of up to 1,600 characters. The demo requests one slice per file. Skill instructions reach the API through a tool response.
5. Only an explicit export enables rendering. Validate sections and format, then run the bundled worker. Arbitrary Python supplied by a model or skill is never evaluated.
6. Save successful chat/code turns, clean temporary files and deliver text plus an optional in-memory attachment. A delivery error can occur after history is committed.

## Boundaries

This version targets a single local owner on Linux. Separate processes limit parser resources but do not sandbox the filesystem or network. Use trusted documents. The first tokenizer run may download vocabulary data. GitHub requests occur only on explicit import. The application has no cloud inference endpoint.

Build order is explicit in `build.py`. Keep bundle-level symbols distinct and write project imports as single-line `from zetta.… import …`. The Heroku adapter uses relative imports resolved by its host loader. Run tests against both sources and bundle after changing the layout.
