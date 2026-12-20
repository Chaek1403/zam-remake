def split_text(text, limit=4000):
    """Bound plain text by UTF-16 units, keeping whole lines where possible."""
    if limit < 2:
        raise ValueError("limit")
    start = last_break = used = 0
    for i, char in enumerate(text):
        size = 2 if ord(char) > 65535 else 1
        if used + size > limit:
            cut = last_break if last_break > start else i
            yield text[start:cut]
            start = cut
            used = len(text[start:i].encode("utf-16-le")) // 2
        used += size
        if char == "\n":
            last_break = i + 1
    if start < len(text):
        yield text[start:]


def delivery_mode(mode, target="current"):
    if target != "current" or mode not in ("edit", "reply", "send"):
        raise ValueError("Unsupported destination")
    return mode


async def deliver(message, plan, *, topic=0):
    # Authorization is checked by the adapter before dispatch.
    mode = delivery_mode(plan["delivery"], plan.get("target", "current"))
    if mode == "edit" and not message.out:
        mode = "reply"
    if set(plan) - {"messages", "target", "delivery"}:
        raise ValueError("Unsupported destination")
    import io
    files=[]
    chunks = []
    for item in plan["messages"]:
        if item["type"]=="file" and item["name"] in ("ZAM.pdf","ZAM.docx","ZAM.pptx") and not files:
            stream=io.BytesIO(item["data"])
            stream.name=item["name"]
            files.append(stream)
            continue
        if item["type"] != "text":
            raise ValueError("Unsupported content")
        chunks.extend(split_text(item["content"]))
    if not 1 <= len(chunks) <= 5:
        raise ValueError("Invalid message count")
    options = {"parse_mode": "html", "link_preview": False}
    if mode == "send" and topic:
        options["reply_to"] = topic
    send = {"edit": message.edit, "reply": message.reply}.get(mode)
    if mode == "send":
        send = message.respond
    await send(render_html(chunks[0]), **options)
    for chunk in chunks[1:]:
        await message.reply("↳ " + chunk, parse_mode=None, link_preview=False)
    for stream in files:
        await message.reply(file=stream,force_document=True)


def render_html(text):
    from html import escape
    lines = text.split("\n")
    output=[]
    for i, line in enumerate(lines):
        value=escape(line)
        if i == 0 or (line.startswith("💡 Ответ") and i == 3):
            value=f"<b>{value}</b>"
        elif (i==1 and lines[0]=="❔ Запрос:") or line.startswith("."):
            value=f"<code>{value}</code>"
        output.append(value)
    return "\n".join(output)
