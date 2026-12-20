# Zetta AI Models (ZAM)

[Русский](README.md) · **English** · [Documentation](https://chaek1403.github.io/zam-remake/#english) · [Architecture](ARCHITECTURE.md)

ZAM is a [Heroku Userbot](https://github.com/Heroku-userbot/Heroku) module for managing conversations, roles and documents in Telegram. It rebuilds [Zetta for Hikka](https://github.com/Chaek1403/Zetta-Hikka-AI) around an independent core and a Telegram adapter.

> [!NOTE]
> **1.0.0** supports Gemini Helium High through a local Antigravity Hub. The server defaults to an offline demo. Live requests use the signed-in Antigravity account and consume its quota.

[Gemini setup](docs/GEMINI.md) · [Target architecture HTML](docs/architecture.html)

The MVP targets Heroku Userbot. Standalone and Telegram Bot API adapters are planned. [MVP validation notes (Russian)](docs/MVP.md)

## Cloud APIs

[Provider setup](docs/PROVIDERS.md) · OpenAI, Anthropic, OpenRouter, DeepSeek, Gemini and Qwen. Store keys locally. Add a model under `.zam`, select it with `.zai --model 2 request` and stop with `.zstop`. History is sent to the selected API unless you use `--once`.

## Features

- Separate conversation histories for chats and topics, SQLite search and pinned facts.
- Token counting and automatic history compaction to fit the context budget.
- Markdown roles with import and editing through Telegram.
- Built-in and custom skills with `SKILL.md` imports pinned to a GitHub commit SHA.
- Text extraction from PDF, DOCX, DOC, TXT and MD files, including Telegram albums.
- Text export to PDF, DOCX and PPTX.
- Owner-controlled settings and optional guest access.

## Contacts and links

In Saved Messages, use .zam friend add Alex @username and approve with .zam confirm CODE. Friends can send text-only .zai requests in private via separate Gemini sessions without tools. This uses the owner’s quota. Revoke with .zam friend del Alex.

Include one public HTTPS URL in .zai to read a page, or request a GitHub SKILL.md import by file URL. Review the file and run .zskill confirm CODE in the original topic.

## Search, knowledge and skill collections

Use `.zai --web query` for Bing search. Low-relevance programming queries may also go to Stack Overflow. Reply to text or a document with `.zam kb add Title`. Use `.zam kb`, `.zam kb find keyword` and `.zam kb del number` to manage local references. Preview a repository with `.zskill repo https://github.com/OWNER/REPO`, then select up to eight Markdown skills with `.zskill install CODE 1 3`.

## Quick start

### Telegram installation

ZAM requires Linux, Python 3.10 and a working Heroku Userbot installation. Follow the [setup guide](https://chaek1403.github.io/zam-remake/#english) to install dependencies and start the local API. Send [ZAM.py](dist/ZAM.py) to Saved Messages and reply to the file with `.lm`.

Run `.zam text` to verify that the module loaded and `.zmodel` to check the API connection.

### Console demo without Telegram

```sh
git clone https://github.com/Chaek1403/zam-remake.git
cd zam-remake
python3.10 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m adapters.console
```

Enter `.zai Hello` to send a test request and `.exit` to quit. On first use, `tiktoken` may download its vocabulary.

## Common commands

| Command | Purpose |
| --- | --- |
| `.zam` | Open the menu |
| `.zai <request>` | Send a request or process attachments by replying to a message |
| `.zremember <note>` | Update the topic profile using the main model without conversation history |
| `.zmemory` | Display the profile and pinned facts in the current chat |
| `.zforget profile` | Delete the local topic profile |
| `.zai --once <request>` | Keep the role, skip history, facts and local turn storage |
| `.zai --model <model> <request>` | Override the model for one turn |
| `.znew <name>` | Create a conversation |
| `.zrole <name> <instructions>` | Save and activate a role |
| `.zskill` | List available skills |
| `.zexport pdf <text>` | Create a PDF from text |
| `.help ZAM` | Show module help |

Ask Gemini to reply to the command or send a separate message. By default ZAM edits the command. Delivery stays in the original chat and topic. Gemini receives the chat type and available group or channel title. Antigravity retains its own transcripts even with `--once`.

Use .zam access in Saved Messages. Light restricts delivery to the current chat. Standard (default) accepts .zai --to @username --read 5 draft a reply. Advanced allows the model to pick owner-approved recipients. Read content goes to Gemini and may persist in Antigravity. [Configuration and limits](docs/GEMINI.md).

## Documentation

- [English setup and usage guide](https://chaek1403.github.io/zam-remake/#english)
- [Full command reference (Russian)](https://chaek1403.github.io/zam-remake/#commands)
- [File formats, limits and retention (Russian)](https://chaek1403.github.io/zam-remake/#files)
- [Skill format and imports (Russian)](https://chaek1403.github.io/zam-remake/#skills)
- [Project layout and request lifecycle](ARCHITECTURE.md)

<details>
<summary>Attachment processing diagram</summary>

![Attachment processing in ZAM](assets/flow-en.svg)

</details>

## Build and test

Install the [system dependencies for document processing](https://chaek1403.github.io/zam-remake/#english), activate the virtual environment and run these commands from the repository root.

```sh
python build.py
python -m unittest discover -s tests
```

The builder generates `dist/ZAM.py` from `zetta/`, `adapters/heroku/` and `builtin_skills/`.
