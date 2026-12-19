---
name: heroku-development
description: Review a Heroku Userbot module for loader and command compatibility.
---
Use the Heroku Userbot loader.Module lifecycle. Check owner permissions before reading replies, escape Telegram HTML and release resources in on_unload. Keep client_ready nonblocking. Provide text fallback for inline forms. Never install generated code automatically. Distinguish offline loader checks from real Telegram tests.
