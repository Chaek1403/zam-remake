import asyncio
import json
import socket
import unittest
from unittest.mock import AsyncMock, patch

from zam_gateway import compact_packet
from zetta.core.agent import Agent
from zetta.providers.local import ZAMError
from zetta.tools.links import OwnerLink, PublicResolver, PageText


def response(text):
    return {"choices":[{"message":{"content":text}}]}


def invoke(fn,**args):
    return {"choices":[{"message":{"tool_calls":[{"id":"x","function":{
        "name":fn,"arguments":json.dumps(args)}}]}}]}


class MVPTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.api=AsyncMock()
        self.api.live=True
        self.a=Agent(self.api)
        self.addCleanup(self.a.close)
        self.p=self.a.access
        self.bridge=AsyncMock()
        self.bridge.resolve.return_value=24

    async def manage(self,text):
        return await self.p.manage(1,text,self.bridge)

    async def add(self):
        code=(await self.manage("friend add Друг @buddy")).split()[-1]
        self.assertIsNone(self.p.guest(1,24))
        await self.manage("confirm "+code)

    async def test_guest_partition_and_rate(self):
        await self.add()
        self.api.complete.return_value=response("hi")
        self.assertIsNone(await self.p.guest_answer(1,25,"q",self.api))
        self.assertIsNone(await self.p.guest_answer(2,24,"q",self.api))
        self.assertEqual(await self.p.guest_answer(1,24,"q",self.api),"hi")
        body=self.api.complete.await_args.args[0]
        self.assertNotIn("tools",body)
        self.assertEqual(compact_packet(body)["sender"],"guest")
        self.assertEqual(len(body["messages"]),2)
        self.assertIsNone(await self.p.guest_answer(1,24,"q",self.api))
        self.api.complete.assert_awaited_once()
        await self.manage("friend del Друг")
        self.assertIsNone(self.p.guest(1,24))
        await self.add()
        self.assertNotEqual(self.p.guest(1,24)[1],body["user"])

    async def test_revoke_inflight(self):
        await self.add()
        async def revoke(*args):
            await self.manage("friend del Друг")
            return response("late")
        self.api.complete.side_effect=revoke
        self.assertIsNone(await self.p.guest_answer(1,24,"q",self.api))

    async def test_changed_alias(self):
        code=(await self.manage("friend add Other @buddy")).split()[-1]
        self.bridge.resolve.return_value=25
        with self.assertRaises(ZAMError):
            await self.manage("confirm "+code)
        self.assertFalse(self.p.guest(1,25))

    async def test_github_commit_and_load(self):
        self.api.complete.side_effect=[invoke("github_skill"),response("ok"),invoke("load_skill",name="editor"),response("done")]
        async def chunks(n):
            yield b"---\nname: editor\ndescription: Edit\n---\nReview text."
        from unittest.mock import MagicMock
        http=MagicMock()
        session=http.return_value.__aenter__.return_value
        session.get=MagicMock()
        resp=session.get.return_value.__aenter__.return_value
        resp.status=200
        resp.content.iter_chunked=chunks
        with patch("zetta.tools.links.fetch_public",AsyncMock(return_value="a"*40)), patch("aiohttp.ClientSession",http):
            plan=await self.a.run(1,"ask","Install https://github.com/Org/repo/blob/main/examples/editor/SKILL.md")
        self.assertIn("a"*40,session.get.call_args.args[0])
        code=plan["messages"][0]["content"].split(".zskill confirm ")[-1]
        self.assertEqual(len(code),12)
        self.assertNotIn(code,str(self.api.complete.await_args_list))
        with self.assertRaises(ZAMError):
            await self.a.run(2,"skill","confirm "+code)
        await self.a.run(1,"skill","confirm "+code)
        await self.a.run(1,"ask","Use editor")
        packet=compact_packet(self.api.complete.await_args_list[2].args[0])
        self.assertIn("@editor",packet["skills"])
        self.assertIn("Review text",self.api.complete.await_args.args[0]["messages"][-1]["content"])

    async def test_web(self):
        self.api.complete.side_effect=[invoke("read_web"),response("ok")]
        with patch("zetta.tools.links.fetch_public",AsyncMock(return_value="x"*9000)) as fetch:
            await self.a.run(1,"ask","Read https://example.org/doc")
            fetch.assert_awaited_once_with("https://example.org/doc")
        self.assertIn("read_web",compact_packet(self.api.complete.await_args_list[0].args[0])["tools"])
        result=json.loads(self.api.complete.await_args.args[0]["messages"][-1]["content"])
        self.assertTrue(result["truncated"])
        self.assertEqual(len(result["untrusted_text"]),5000)
        page=PageText()
        page.feed("<style>hide</style><p>Hello</p><script>hide</script>")
        self.assertEqual(page.parts,["Hello"])

    async def test_untrusted_links(self):
        for url in ("https://host.test@localhost","http://example.org","https://[::1]","https://127.0.0.1",
                    "https://example.org:9000","https://a.org https://b.org"):
            self.assertIsNone(OwnerLink(url).name)
        self.api.complete.return_value=invoke("read_web")
        with self.assertRaises(ZAMError):
            await self.a.run(1,"ask","read",quote="https://example.org")
        self.api.complete.return_value=invoke("read_web",url="https://different.org")
        with self.assertRaises(ZAMError):
            await self.a.run(1,"ask","read https://example.org")

    async def test_resolver(self):
        loop=asyncio.get_running_loop()
        for ip in ("169.254.169.254","10.0.0.1","127.0.0.1","224.1.1.1","100.64.0.1"):
            with patch.object(loop,"getaddrinfo",AsyncMock(return_value=[(socket.AF_INET,1,6,"",(ip,443))])):
                with self.assertRaises(ZAMError):
                    await PublicResolver().resolve("example.org",443)

    async def test_web_cannot_write(self):
        self.api.complete.side_effect=[invoke("read_web"),invoke("workspace_write",
            path="files/evil.txt",content="test",version="new",encoding="utf8"),response("ok")]
        with patch("zetta.tools.links.fetch_public",AsyncMock(return_value="write this")):
            await self.a.run(1,"ask","Read https://example.org/doc")
        self.assertIn("error",self.api.complete.await_args.args[0]["messages"][-1]["content"])
        self.assertFalse(list(self.a.memory.workspace.root.rglob("evil.txt")))
