<p align="center"><a href="README.md">Русский</a> · <strong>English</strong></p>

![Zetta](assets/zetta.svg)

# Zetta AI Models · 0.4.0

**What if you could just reply to a document in Telegram?**

Say someone sends a Word contract and two PDF estimates as an album. I want to reply with `.zai Compare the deadlines` without putting three entire documents into the conversation history.

That’s one of the reasons I rebuilt [my original Zetta module for Hikka](https://github.com/Chaek1403/Zetta-Hikka-AI). Heroku Userbot handles Telegram. The core manages conversations, roles and tools independently, so you can test it without a Telegram account.

> **This release uses a local demo API.** It requests the first 1,600 characters of each attachment and reports how many files it read. It cannot compare deadlines, translate or write original content yet. No cloud key is needed. Telegram messages are in Russian.

[Read the guide](https://chaek1403.github.io/zam-remake/#english) · [Page source](docs/index.html) · [Heroku module](dist/ZAM.py) · [Project layout](ARCHITECTURE.md)

## Try it in Telegram

After setup, open `.zam`. Text mode works without an inline bot. Start with a couple of short, non-sensitive files.

| Command | Result |
| --- | --- |
| Reply with `.zai Read the attachments` | See how many documents were read |
| `.zrole editor Keep the author's voice` | Save and activate `editor.md` |
| `.znew article` | Start a separate conversation. Use `.zuse main` to return |
| `.zskill` | List built-in and custom skills |
| `.zexport pptx Changes \| Tests \| Next steps` | Get a three-slide presentation |

Use `|` to separate slides or sections. Reply to text with `.zexport pdf` to turn it into a PDF. The command and result are visible to the chat.

## How Zetta reads attachments

![File handling in ZAM](assets/flow-en.svg)

The adapter saves each request’s files in a private temporary directory. The API initially receives names, sizes and request-scoped IDs. It must call `read_document` to request text. Local paths stay inside Zetta.

Temporary copies are removed when the request finishes, including on ordinary errors. Telegram keeps the originals. SQLite retains the question and final answer, including any personal information in them, until you clear the conversation.

## Run without Telegram

From the project root on Linux with Python 3.10, run

```sh
python3.10 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m adapters.console
```

Type `.zai Hello` and then `.exit` for a quick HTTP and memory check. The first run may download the tokenizer vocabulary. See the [guide](https://chaek1403.github.io/zam-remake/#english) for document dependencies and Telegram setup.

## Build and test

```sh
python build.py
python -m unittest discover -s tests
```

The builder packages the core, built-in instructions, document worker and adapter into `dist/ZAM.py`. Install dependencies separately. Telegram integration requires a working [Heroku Userbot](https://github.com/CodDrago/Heroku) installation. Standalone bots and cloud models are planned.
