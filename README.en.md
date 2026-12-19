# Zetta AI Models (ZAM)

[Русский](README.md) · **English** · [Documentation](https://chaek1403.github.io/zam-remake/#english) · [Architecture](ARCHITECTURE.md)

ZAM is a [Heroku Userbot](https://github.com/Heroku-userbot/Heroku) module for managing conversations, roles and documents in Telegram. It rebuilds [Zetta for Hikka](https://github.com/Chaek1403/Zetta-Hikka-AI) around an independent core and a Telegram adapter.

> [!NOTE]
> **Version 0.4.0 uses a local demo API.** The server simulates model responses and calls tools. File extraction and export run locally. Text generation, translation and content analysis are unavailable. The Telegram interface is in Russian.

## Features

- Separate conversation histories for chats and topics, SQLite search and pinned facts.
- Token counting and automatic history compaction to fit the context budget.
- Markdown roles with import and editing through Telegram.
- Built-in and custom skills with `SKILL.md` imports pinned to a GitHub commit SHA.
- Text extraction from PDF, DOCX, DOC, TXT and MD files, including Telegram albums.
- Text export to PDF, DOCX and PPTX.
- Owner-only commands and inline menus.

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
| `.znew <name>` | Create a conversation |
| `.zrole <name> <instructions>` | Save and activate a role |
| `.zskill` | List available skills |
| `.zexport pdf <text>` | Create a PDF from text |
| `.help ZAM` | Show module help |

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
