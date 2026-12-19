import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock
from aiohttp import web
from build import ROOT, build
from server import create_app
from zetta.core import Agent, ZAMError
from zetta.memory import tokens
from zetta.providers.local import LocalProvider
from zetta.core.delivery import deliver, split_text


class TestZAM(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"test.sqlite3"
        self.runner=web.AppRunner(create_app("test"),access_log=None)
        await self.runner.setup()
        await web.TCPSite(self.runner,"127.0.0.1",0).start()
        self.port=self.runner.addresses[0][1]
        self.api=LocalProvider(self.port,"test")
        self.agent=Agent(self.api,self.path)

    async def asyncTearDown(self):
        self.agent.close()
        await self.runner.cleanup()
        self.tmp.cleanup()

    async def cmd(self,action="ask",text="привет",quote="",scope=1):
        return (await self.agent.run(scope,action,text,quote))["messages"][0]["content"]

    async def test_auth(self):
        with self.assertRaisesRegex(ZAMError,"401"):
            await LocalProvider(self.port,"wrong").models()
        with self.assertRaisesRegex(ZAMError,"400"):
            await self.api.complete({"messages":[],"model":"invalid"})

    async def test_requests(self):
        spy = AsyncMock(wraps=self.api)
        self.agent.provider = spy
        await self.cmd("model","demo-fast")
        await self.cmd()
        await self.cmd("ask","объясни","текст")
        payload = spy.complete.await_args.args[0]
        self.assertEqual(payload["model"], "demo-fast")
        self.assertEqual([m["role"] for m in payload["messages"]], ["user", "assistant", "user"])
        self.assertEqual(json.loads(payload["messages"][-1]["content"])["quoted_text"], "текст")

    async def test_isolation(self):
        for scope in [(1, 2, 3), (1, 2, 4), (1, 3, 3), (2, 2, 3)]:
            self.assertIn("№1", await self.cmd(scope=scope))

    async def test_concurrent(self):
        replies=await asyncio.gather(*(self.cmd() for _ in range(8)))
        for i, reply in enumerate(replies, 1):
            self.assertIn(f"№{i}",reply)

    async def test_clear(self):
        await self.cmd()
        await self.cmd("clear","")
        self.assertNotIn("привет",await self.cmd("find","привет"))
        self.assertIn("№1",await self.cmd())

    async def test_errors(self):
        await self.cmd()
        for answer in [{}, {"choices": []}, {"choices":[{"message":{"content":""}}]}]:
            self.agent.provider=AsyncMock()
            self.agent.provider.complete.return_value=answer
            with self.assertRaises(ZAMError):
                await self.cmd()
        self.agent.provider=self.api
        self.assertIn("№2",await self.cmd())

    async def test_invalid(self):
        for action,text in [("model","wrong"),("ask",""),("bad",""),("context","1"),("use","bad")]:
            with self.assertRaises(ZAMError):
                await self.cmd(action,text)

    async def test_delivery(self):
        msg=AsyncMock()
        msg.out=True
        await deliver(msg,{"delivery":"edit","messages":[{"type":"text","content":"🟣"*2100}]})
        msg.edit.assert_awaited_once()
        msg.reply.assert_awaited_once()
        with self.assertRaises(ValueError):
            await deliver(msg,{"delivery":"bot","messages":[]})

    async def test_split(self):
        for text in ("\n"+"💜"*5000,"a"*4000+"🟣"*2,"тест\n"*2000):
            parts=list(split_text(text))
            self.assertEqual("".join(parts),text)
            self.assertTrue(all(0<len(p.encode("utf-16-le"))<=8000 for p in parts))

    async def test_build(self):
        self.assertEqual((ROOT/"dist/ZAM.py").read_text(),build())

    async def test_restart(self):
        await self.cmd("role","математик объясняй")
        await self.cmd("remember","мята")
        await self.cmd()
        self.agent.close()
        self.agent=Agent(self.api,self.path)
        self.assertIn("математик",await self.cmd("status"))
        self.assertIn("мята",await self.cmd("memory"))
        self.assertIn("№2",await self.cmd())
        await self.cmd("forget","1")
        self.assertNotIn("мята",await self.cmd("memory"))

    async def test_sessions(self):
        await self.cmd()
        await self.cmd("new","код")
        self.assertIn("№1",await self.cmd())
        await self.cmd("use","main")
        self.assertIn("№2",await self.cmd())

    async def test_tools(self):
        await self.cmd("route","rewrite demo-code")
        self.assertIn("demo-code",await self.cmd("rewrite","короче","пример"))
        self.assertIn("demo-fast",await self.cmd("translate","de","пример"))
        self.assertIn("№1",await self.cmd())
        self.assertIn("demo-fast",await self.cmd("stats"))

    async def test_compact(self):
        self.assertEqual(tokens("Привет"),2)
        await self.cmd("context","2048")
        for i in range(6):
            await self.cmd("ask",str(i)+" мята"*150)
        self.assertGreater(self.agent.memory.load("1")["sessions"]["main"]["last"],0)
        self.assertIn("0 мята",await self.cmd("find","0 мята"))
        await self.cmd("compact","")
        self.assertIn("0 мята",await self.cmd("find","0 мята"))
        with self.assertRaises(ZAMError):
            await self.cmd("ask","мята "*5000)

    async def test_role_context_and_facts(self):
        spy=AsyncMock(wraps=self.api)
        self.agent.provider=spy
        await self.cmd("role","teacher","explain step by step")
        await self.cmd("remember","python")
        await self.cmd()
        payload=spy.complete.await_args.args[0]
        self.assertEqual([x["content"] for x in payload["messages"][:2]],["explain step by step","python"])
        await self.cmd("rewrite","короче","hello")
        payload=spy.complete.await_args.args[0]
        self.assertNotIn("step by step",str(payload))
        self.assertNotIn("python",str(payload))

    async def test_role_delete(self):
        await self.cmd("role","помощник объясняй")
        await self.cmd("new","новый")
        await self.cmd("role","del помощник")
        await self.cmd("use","main")
        self.assertNotIn("помощник",await self.cmd("status"))

    async def test_failure_preserves_history(self):
        await self.cmd()
        self.agent.provider=AsyncMock()
        self.agent.provider.complete.side_effect=asyncio.TimeoutError
        with self.assertRaises(ZAMError):
            await self.cmd()
        self.agent.provider=self.api
        self.assertIn("№2",await self.cmd())
