"""Offline integration using the installed Heroku loader, with fake account and messages."""
import asyncio
from importlib.machinery import ModuleSpec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, AsyncMock

import tempfile, sys, os
tmp=tempfile.TemporaryDirectory()
os.environ["ZAM_STATE_DIR"]=tmp.name
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tests"))
import test_server
sys.argv += ["--data-root",tmp.name]
from heroku import main, loader  # main must initialize before loader
from heroku.types import get_commands


async def smoke():
    runner=await test_server.start()
    name = "heroku.modules.zam_test"
    src = (Path(__file__).resolve().parents[1] / "dist/ZAM.py").read_text()
    spec = ModuleSpec(name, loader.StringLoader(src, f"<external {name}>"),
                      origin=f"<external {name}>")
    client = SimpleNamespace(tg_id=123)
    registry = SimpleNamespace(client=client, allclients=[client], modules=[],
                               db=MagicMock(), inline=MagicMock(), lookup=lambda name: None,
                               get_prefix=lambda: ".", get_prefixes=lambda: ["."])
    registry._db = registry.db
    registry.complete_registration = loader.Modules.complete_registration.__get__(registry)
    mod = await loader.Modules.register_module(registry, spec, name, "<string>")
    assert mod in registry.modules and mod.is_external
    commands = get_commands(mod)
    assert set(commands) >= {"zam", "zai", "zmodel", "zclear"}, commands
    await mod.client_ready()

    async def invoke(line, sender=123, quote=""):
        message = SimpleNamespace(out=True, sender_id=sender, chat_id=456, message=line,
                                  is_reply=bool(quote), edit=AsyncMock(), reply=AsyncMock(),
                                  get_reply_message=AsyncMock(return_value=SimpleNamespace(raw_text=quote)))
        await commands[line.split()[0][1:]](message)
        message.reply.assert_not_awaited()
        if sender != 123:
            message.edit.assert_not_awaited()
            return
        assert message.edit.await_count in (1,2)
        return message.edit.await_args.args[0]

    assert "Демо" in await invoke(".zam")
    assert "demo-code" in await invoke(".zmodel demo-code")
    assert "№1" in await invoke(".zai тест")
    assert "№2" in await invoke(".zai", quote="Пример")
    await invoke(".zai чужой", sender=789)
    assert "очищена" in await invoke(".zclear")
    assert "№1" in await invoke(".zai заново")
    scope=(123,456,0)
    title,rows=await mod._menu(scope)
    assert "Zetta AI Models" in title and len(rows)==4
    assert all(b["force_me"] for row in rows for b in row)
    for page in ("model","sessions","route","facts","context","role","stats","commands","ask_clear"):
        title,rows=await mod._menu(scope,page)
        assert rows[-1][0]["args"][1]=="status", page
    call=SimpleNamespace(from_user=SimpleNamespace(id=789),edit=AsyncMock(),answer=AsyncMock())
    await mod._click(call,scope,"model","demo-fast",0)
    call.edit.assert_not_called()
    call.from_user.id=123
    await mod._click(call,scope,"model","demo-fast",0)
    assert "Модель изменена" in call.edit.await_args.args[0]
    assert "&lt;b&gt;" in await invoke(".zai <b>")
    assert "💜" not in await invoke(".zai")
    async def download(file):
        file.write(b"sample")
    def item(idx,group):
        return SimpleNamespace(id=idx,chat_id=456,grouped_id=group,sender_id=555,document=True,
             raw_text="",file=SimpleNamespace(name="../same.txt",size=6),download_media=download)
    one=item(10,1)
    client.get_messages=AsyncMock(return_value=[one,item(11,1),item(12,2),None])
    msg=SimpleNamespace(out=True,sender_id=123,chat_id=456,message=".zai прочитай",is_reply=True,
        edit=AsyncMock(),reply=AsyncMock(),get_reply_message=AsyncMock(return_value=one))
    await commands["zai"](msg)
    assert "проверено: 2" in msg.edit.await_args.args[0],msg.edit.await_args
    assert not list(Path(tmp.name).rglob("job-*"))
    await mod.on_unload()
    await runner.cleanup()
    assert mod.agent is None
    print("OK: Heroku registration, commands, ownership, reply, reset, unload")


asyncio.run(smoke())
