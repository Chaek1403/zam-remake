import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock
from zipfile import ZipFile
from aiohttp import web
from server import create_app
from zetta.core import Agent, ZAMError
from zetta.providers.local import LocalProvider
from zetta.core.delivery import deliver


class Documents(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.runner=web.AppRunner(create_app("offline"),access_log=None)
        await self.runner.setup()
        site=web.TCPSite(self.runner,"127.0.0.1",0)
        await site.start()
        self.spy=AsyncMock(wraps=LocalProvider(self.runner.addresses[0][1],"offline"))
        self.agent=Agent(self.spy,self.root/"test.db")
        self.run_cmd=self.agent.run

    async def asyncTearDown(self):
        self.agent.close()
        await self.runner.cleanup()
        self.tmp.cleanup()

    async def test_migrate(self):
        memory=self.agent.memory
        p=memory.load("1")
        p["roles"]["учитель"]="Пример"
        memory.db.execute("insert into profiles values (?,?)",("1",json.dumps(p)))
        await self.run_cmd(1,"role","учитель")
        path=next(self.root.rglob("учитель.md"))
        self.assertEqual(path.read_text(),"Пример")
        self.assertEqual(path.stat().st_mode & 0o777,0o600)
        self.assertNotIn("roles",json.loads(memory.db.execute("select data from profiles").fetchone()[0]))
        self.assertFalse(memory.load("2")["roles"])
        path.write_text("Правка")
        self.assertEqual(memory.load("1")["roles"]["учитель"],"Правка")
        await self.run_cmd(1,"role","del учитель")
        self.assertFalse(path.exists())

    async def test_roundtrip(self):
        docs=[]
        for fmt in ("pdf","docx","pptx"):
            plan=await self.run_cmd(1,"export",fmt+" Проверка текста | Раздел два")
            msg=AsyncMock()
            msg.out=True
            await deliver(msg,plan)
            stream=msg.reply.await_args.kwargs["file"]
            path=self.root/stream.name
            path.write_bytes(stream.getvalue())
            if fmt=="pptx":
                with ZipFile(path) as z:
                    self.assertIn("Раздел два",z.read("ppt/slides/slide2.xml").decode())
            else:
                docs.append(path)
        self.spy.reset_mock()
        result=await self.run_cmd(2,"ask","Сравни",paths=docs)
        self.assertIn("проверено: 2",str(result))
        calls=self.spy.complete.await_args_list
        self.assertEqual(len(calls),3)
        self.assertNotIn("Проверка текста",str(calls[0]))
        self.assertNotIn(str(self.root),str(calls))
        self.assertEqual(str(calls[-1]).count("Проверка текста"),2)
        self.assertFalse(self.agent.memory.search("2","main","Проверка текста"))
        self.assertFalse(list(self.root.rglob("job-*")))

    async def test_lazy(self):
        raw="---\nname: review\ndescription: Review text\n---\nSecret marker"
        await self.run_cmd(1,"skill","add",raw)
        self.assertNotIn("review —",str(await self.run_cmd(2,"skill")))
        await self.run_cmd(1,"ask","@review hi")
        self.assertNotIn("Secret marker",str(self.spy.complete.await_args_list[0]))
        self.assertIn("Secret marker",str(self.spy.complete.await_args))
        for bad in ("pdf","../outside"):
            with self.assertRaises(ZAMError):
                await self.run_cmd(1,"skill","add",raw.replace("review",bad))
        await self.run_cmd(1,"skill","del review")

    async def test_invalid(self):
        file=self.root/"broken.pdf"
        file.write_bytes(b"broken")
        with self.assertRaises(ZAMError):
            await self.run_cmd(1,"ask","Read",paths=[file])
        self.assertFalse(list(self.root.rglob("job-*")))
        self.assertFalse(self.agent.memory.recent("1","main",0))

    async def test_forged_id(self):
        self.agent.provider=AsyncMock()
        self.agent.provider.complete.return_value={"choices":[{"message":{"tool_calls":[{
            "id":"c","function":{"name":"read_document","arguments":json.dumps({"id":"../../private","offset":0})}}]}}]}
        with self.assertRaises(ZAMError):
            await self.run_cmd(1,"ask","Read",paths=[self.root/"ignored.txt"])

    async def test_expired(self):
        import os
        ws=self.agent.memory.workspace
        old=ws.scratch/"job-abcd1234"
        old.mkdir()
        (old/"test.txt").write_text("abc")
        os.utime(old,(1,1))
        other=ws.scratch/"keep"
        other.mkdir()
        os.utime(other,(1,1))
        ws.sweep()
        self.assertFalse(old.exists())
        self.assertTrue(other.exists())

    async def test_pinned_import(self):
        from unittest.mock import patch, MagicMock
        async def chunks(size):
            yield b"---\nname: example\ndescription: test\n---\nDemo"
        http=MagicMock()
        resp=http.return_value.__aenter__.return_value
        resp.get=MagicMock()
        response=resp.get.return_value.__aenter__.return_value
        response.status=200
        response.content.iter_chunked=chunks
        with patch("zetta.skills.registry.aiohttp.ClientSession",http):
            with self.assertRaises(ZAMError):
                await self.run_cmd(1,"skill","github org/repo main SKILL.md")
            result=await self.run_cmd(1,"skill","github org/repo "+"a"*40+" test/SKILL.md")
            self.assertNotIn("example",str(await self.run_cmd(1,"skill")))
            cmd=result["messages"][0]["content"].split(".zskill ")[-1]
            await self.run_cmd(1,"skill",cmd)
            self.assertIn("example",str(await self.run_cmd(1,"skill")))
