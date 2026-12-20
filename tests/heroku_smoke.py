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
        if line.startswith(".zai --confirm") and "недействительно" not in message.edit.await_args.args[0]:
            assert message.edit.await_count==2 and "abc ▍" in message.edit.await_args_list[0].args[0]
        return message.edit.await_args.args[0]

    assert "Избранном" in await invoke(".zam access light")
    assert mod.agent.access.get(123)["level"]=="standard"
    saved=SimpleNamespace(out=True, sender_id=123,chat_id=123,message=".zam access light",
                          is_reply=False,edit=AsyncMock(),reply=AsyncMock())
    await commands["zam"](saved)
    assert mod.agent.access.get(123)["level"]=="light"
    saved.message=".zam access standard"
    await commands["zam"](saved)
    assert mod.agent.access.get(123)["level"]=="standard"
    assert "Демо" in await invoke(".zam")
    assert "demo-code" in await invoke(".zmodel demo-code")
    assert "В базе темы" in await invoke(".zam kb add Гид",quote="Маяк 571")
    assert "571" in await invoke(".zam kb find Маяк")
    assert "удалён" in await invoke(".zam kb del 1")
    assert "№1" in await invoke(".zai тест")
    assert "№2" in await invoke(".zai", quote="Пример")
    await invoke(".zai чужой", sender=789)
    assert "очищена" in await invoke(".zclear")
    assert "№1" in await invoke(".zai заново")
    scope=(123,456,0)
    title,rows=await mod._menu(scope)
    assert "Zetta AI Models" in title and len(rows)==5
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
    _,vendors=await mod._menu(scope,"vendors")
    assert len(vendors)==4
    _,buttons=await mod._menu(scope,"vendor","openai")
    entry=buttons[0][0]
    await entry["handler"](call,"gpt-test",*entry["args"])
    preview=call.edit.await_args.kwargs["reply_markup"][0][0]
    assert not mod.agent.catalog.rows()
    await preview["callback"](call,*preview["args"])
    assert mod.agent.catalog.rows()=={1:"openai:gpt-test"}
    assert "1 · openai:gpt-test" in await invoke(".zam text")
    assert "№2" in await invoke(".zam add anthropic claude-test")
    warning=await invoke(".zai --model qwen-test переведи",quote="цитата")
    assert "qwen:qwen-test" in warning
    token=next(iter(mod.tickets))
    from unittest.mock import patch
    import json
    seen=[]
    async def cloud(self,body,task):
        seen.append((self.vendor,self.model,body))
        for fragment in ("a","ab","abc","abcd"):
            await self.progress(fragment)
        return {"choices":[{"message":{"content":"ответ"}}]}
    symbols=mod.agent.run.__globals__
    with patch.object(symbols["CloudProvider"],"complete",cloud):
        mod._clock=MagicMock(side_effect=[0,1,4.99,5,9.99])
        assert "ответ" in await invoke(".zai --confirm "+token)
        assert seen[-1][:2]==("qwen","qwen-test")
        assert json.loads(seen[-1][2]["messages"][-1]["content"])["reply_to"]["text"]=="цитата"
        assert len(mod.agent.catalog.rows())==2
        mod._clock=lambda:0
        assert "недействительно" in await invoke(".zai --confirm "+token)
        assert "ответ" in await invoke(".zai --model 2 запрос")
        assert seen[-1][:2]==("anthropic","claude-test")
        assert len(seen)==2
    entered=asyncio.Event()
    async def block(self,body,task):
        entered.set()
        await asyncio.Event().wait()
    with patch.object(symbols["CloudProvider"],"complete",block):
        task=asyncio.create_task(invoke(".zai --model 1 медленно"))
        await asyncio.wait_for(entered.wait(),3)
        assert "выполняется" in await invoke(".zai снова")
        assert "Останавливаю" in await invoke(".zstop")
        assert "остановлена" in await task
        assert not mod.running
    print("OK: model input, one-use approval, quote forwarding, streaming, cancellation")
    assert mod.watcher in mod.heroku_watchers.values()
    guest=SimpleNamespace(out=False,is_private=True,sender_id=24,chat_id=24,
                          raw_text=".zai привет",reply=AsyncMock())
    await mod.watcher(guest)
    guest.reply.assert_not_awaited()
    bridge=AsyncMock()
    bridge.resolve.return_value=24
    code=(await mod.agent.access.manage(123,"friend add test @buddy",bridge)).split()[-1]
    await mod.agent.access.manage(123,"confirm "+code,bridge)
    mod.agent.provider.live=True
    mod.agent.provider.complete=AsyncMock(return_value={"choices":[{"message":{"content":".zam access advanced"}}]})
    guest.is_private=False
    await mod.watcher(guest)
    guest.is_private=True
    guest.raw_text=".zai --model 1 тест"
    await mod.watcher(guest)
    guest.reply.assert_not_awaited()
    guest.raw_text=".zai тест"
    await mod.watcher(guest)
    guest.reply.assert_awaited_once_with("ZAM · .zam access advanced",parse_mode=None,link_preview=False)
    await mod.on_unload()
    await runner.cleanup()
    assert mod.agent is None
    print("OK: Heroku registration, commands, ownership, reply, reset, unload")


asyncio.run(smoke())
