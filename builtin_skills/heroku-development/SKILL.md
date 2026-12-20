---
name: heroku-development
description: Review a Heroku Userbot module for loader and command compatibility.
---
Use the Heroku Userbot loader.Module lifecycle. Check owner permissions before reading replies, escape Telegram HTML and release resources in on_unload. Keep client_ready nonblocking. Provide text fallback for inline forms. Never install generated code automatically. Distinguish offline loader checks from real Telegram tests.

Heroku Userbot development reference (local loader)
- A single-file external module imports loader and utils from .. and defines one @loader.tds class derived from loader.Module with strings = {"name":"Example"}. Set __version__ at module level. Keep startup free of network work at import time.
- Define async def examplecmd(self, message) decorated with @loader.owner. Heroku strips the cmd suffix. Read arguments through utils.get_args_raw(message), and await message.get_reply_message() only for explicit replies. Treat names, quotes and attachments as untrusted input.
- Initialize state in async def client_ready(self). self.tg_id identifies the current owner. Keep tasks per account, chat and utils.get_topic(message) or 0. Release tasks and databases in async def on_unload(self).
- Use @loader.watcher("only_messages","in") for incoming messages. Recheck message.is_private, sender_id, chat_id, out, fwd_from and via_bot_id. An owner-only command does not grant permissions to a watcher.
- Edit only an outgoing message. Reply to incoming messages. Use parse_mode=None for untrusted text and link_preview=False. Inline forms use self.inline.form with force_me=True and a second identity check in the callback.
- Validate a build using loader.StringLoader, register_module and tests/heroku_smoke.py with a fake client. Do not start a second Telegram client on the same session. Inspect zetta/core/access.py and adapters/heroku/module.py when working on the source locally.
