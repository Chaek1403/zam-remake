# ZAM · 1.0.0

The entry point selects the adapter. The core receives a scope, action, request, optional quote and request-local file handles. Only the adapter can deliver the result to Telegram. A directory containing only `.gitkeep` marks a planned component.

| Path | Responsibility |
| --- | --- |
| `adapters/heroku/module.py` | Owner checks, command registration, inline menus, replies and album downloads |
| `adapters/console.py` | Small HTTP demo without Telegram |
| `adapters/telegram_bot/`, `adapters/standalone/` | Future entry points, each with its own credentials |
| `zetta/core/` | Agent, context assembly and delivery. Task routing and owner checks live in router.py and permissions.py |
| `zetta/providers/local.py`, `server.py` | Loopback client and authenticated demo server |
| `zetta/providers/{base,openai_compatible,anthropic,google}.py` | Cloud SSE and Anthropic Messages. Google uses the compatible endpoint. catalog.py handles credentials, model IDs and advisory prices |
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
5. Owner chat can render a document on demand. Explicit .zexport additionally requires the selected skill. Validate sections and format, then run the bundled worker. Arbitrary Python supplied by a model or skill is never evaluated.
6. The single conversational model may suggest edit, reply or send to current only. The Heroku adapter delivers text and optional attachments within the original topic. Commit chat/code turns after delivery under the scope lock. An upstream transcript can survive partial delivery. --once omits history and facts, keeping the role and usage counters. No delegated models.

## Contacts and links

An incoming Heroku watcher handles only private .zai text from confirmed Telegram IDs. AccessPolicy isolates each guest in its own Antigravity session without owner context, routes, tools or workspace access. Revocation invalidates pending replies. No contacts are enabled by default.

OwnerLink binds a single public HTTPS URL from the current owner instruction to read_web or github_skill. The model supplies no destination. PublicResolver validates IPv4 records at connection time. GitHub imports resolve a file reference to a commit and stage a single Markdown file for owner confirmation. Topic skills are advertised with @ and opened through load_skill. Workspace skills use workspace_read.

## Access

The owner configures zetta/core/access.py in Saved Messages. Ordinary delivery remains local. Cross-chat tools use isolated grants validated against the owner, policy revision, allowed aliases and pinned peer IDs. Read limits and one-time approvals are enforced by code. Only a previously approved exact per-peer template may be sent without another confirmation. Model packets receive capabilities but no confirmation tokens. See [the guide](docs/GEMINI.md).

## Boundaries

This version targets a single local owner on Linux. Separate processes limit parser resources but do not sandbox the filesystem or network. Use trusted documents. The first tokenizer run may download vocabulary data. GitHub requests occur only on explicit import. With explicit opt-in, zam_gateway.py uses Antigravity Hub on loopback. Gemini inference runs in the cloud. See [the bridge guide](docs/GEMINI.md) and [target diagram](docs/architecture.html).

Build order is explicit in `build.py`. Keep bundle-level symbols distinct and write project imports as single-line `from zetta.… import …`. The Heroku adapter uses relative imports resolved by its host loader. Run tests against both sources and bundle after changing the layout.

## Heroku MVP

The owner manages topic references through .zam kb. SQLite stores only explicitly added texts. search_knowledge returns up to three passages with local source IDs. Attachments are extracted in the bounded document worker. The guest flow, isolated turns and cross-chat grants do not expose this tool.

WebSearch sends only the explicit search terms to Bing. Weak technical results may also trigger a Stack Overflow query. URLs come from the current result set. open_result receives an integer and cannot provide a destination. Both it and read_web use the same public IPv4 resolver. The adapter appends source URLs outside the model response.

SkillRepo resolves a GitHub tree at a pinned commit. The owner selects file numbers using a short-lived preview token. The importer validates every file before replacing the topic's JSON registry in one operation. No scripts, dependencies or arbitrary repository files are installed.
