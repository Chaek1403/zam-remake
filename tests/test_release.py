import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock,patch

from zetta.core.agent import Agent
from zetta.providers.local import ZAMError
from zetta.skills.registry import parse_skill
from zetta.tools.links import WebSearch,OwnerLink,PageText
from zam_gateway import compact_packet

TREE=json.dumps({"tree":[{"path":n+"/SKILL.md","mode":"100644","size":80} for n in ["one","two"]]+[
    {"path":"bad/SKILL.md","mode":"120000","size":5},
    {"path":"../escape/SKILL.md","mode":"100644","size":50},
    {"path":"danger.py","mode":"100755","size":1}]})
SKILL="---\nname: one\ndescription: >\n  multiple\n  lines\nlicense: test\n---\nFirst"
URL="https://github.com/user/repo"
FEED="""<rss><channel><item><title>ignore</title><link>https://127.0.0.1/</link></item>
<item><title>random</title><link>https://example.org/a</link></item>
<item><title>Rust tokio docs</title><link>https://example.org/b</link></item></channel></rss>"""


def done(text):
    return {"choices":[{"message":{"content":text}}]}


def call(name,**params):
    return {"choices":[{"message":{"tool_calls":[{"id":"fixture","function":{
        "name":name,"arguments":json.dumps(params)}}]}}]}


class ReleaseTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.api=AsyncMock()
        self.api.live=True
        self.a=Agent(self.api)
        self.addCleanup(self.a.close)

    async def test_kb(self):
        await self.a.run(1,"kb","add Инструкция","x"*1001+" Маяк 314")
        self.assertIn("314",str(await self.a.run(1,"kb","find Маяк")))
        self.assertNotIn("314",str(await self.a.run(2,"kb","find Маяк")))
        await self.a.run(2,"kb","del 1")
        await self.a.run(1,"clear")
        self.api.complete.side_effect=[call("search_knowledge",query="Маяк"),done("314")]
        await self.a.run(1,"ask","найди Маяк")
        packets=[compact_packet(item.args[0]) for item in self.api.complete.await_args_list]
        self.assertNotIn("314",str(packets[0]))
        self.assertIn("314",str(packets[1]))
        await self.a.run(1,"kb","del 1")
        self.assertNotIn("314",str(await self.a.run(1,"kb","find Маяк")))

    async def test_kb_docx(self):
        from zetta.tools.runtime import worker
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            await worker(folder,{"format":"docx","sections":[["Маяк","Меркурий 173"]]})
            await self.a.run(1,"kb","add Отчёт",paths=[folder/"result.docx"])
            self.assertIn("173",str(await self.a.run(1,"kb","find Меркурий")))
            self.assertEqual(list(self.a.memory.workspace.scratch.iterdir()),[])

    async def test_kb_reject(self):
        await self.a.run(1,"kb","add Topic","data")
        for cmd,text in [("add topic","other"),("add A",""),("add B","x"*250001)]:
            with self.assertRaises(ZAMError):
                await self.a.run(1,"kb",cmd,text)

    async def test_kb_isolation(self):
        await self.a.run(1,"kb","add Message","private")
        self.api.complete.return_value=call("search_knowledge",query="private")
        for scope,text in [(2,"q"),(1,"--once q")]:
            with self.assertRaises(ZAMError):
                await self.a.run(scope,"ask",text)

    async def repo(self):
        self.api.complete.side_effect=[call("github_skills"),done("pending")]
        with patch("zetta.skills.repositories.fetch_public",AsyncMock(side_effect=["a"*40,TREE])):
            result=await self.a.run(1,"ask","Установи навыки из "+URL)
        text=result["messages"][0]["content"]
        self.assertIn("one/SKILL.md",text)
        for val in ("bad/SKILL","escape","danger.py"):
            self.assertNotIn(val,text)
        token=text.split()[-2]
        self.assertNotIn(token,str(self.api.complete.await_args_list))
        return "install "+token+" 1 2"

    async def test_batch(self):
        cmd=await self.repo()
        with self.assertRaises(ZAMError):
            await self.a.run(2,"skill",cmd)
        with patch("zetta.skills.repositories.fetch_public",AsyncMock(side_effect=[SKILL,SKILL.replace("one","two")])) as fetch:
            await self.a.run(1,"skill",cmd)
            self.assertIn("a"*40,fetch.await_args.args[0])
        self.assertIn("two — multiple lines",str(await self.a.run(1,"skill")))
        with self.assertRaises(ZAMError):
            await self.a.run(1,"skill",cmd)
        await self.a.run(1,"skill","del two")
        self.assertNotIn("two —",str(await self.a.run(1,"skill")))

    async def test_batch_failure_is_atomic(self):
        cmd=await self.repo()
        with patch("zetta.skills.repositories.fetch_public",AsyncMock(side_effect=[SKILL,"broken"])):
            with self.assertRaises(ZAMError):
                await self.a.run(1,"skill",cmd)
        self.assertNotIn("one —",str(await self.a.run(1,"skill")))

    async def test_batch_expiry(self):
        cmd=await self.repo()
        with patch("zetta.skills.repositories.time.time",return_value=10**12):
            with self.assertRaises(ZAMError):
                await self.a.run(1,"skill",cmd)

    def test_header(self):
        for text in [SKILL.replace("one","../evil"),SKILL.replace("name:","name: safe\nname:"),SKILL+"a"*17000]:
            with self.assertRaises(ZAMError):
                parse_skill(text)
        self.assertEqual(OwnerLink(URL+"/tree/main/skills").name,"github_skills")

    async def test_search(self):
        self.api.complete.side_effect=[call("open_result",number=1),done("ok")]
        with patch("zetta.tools.links.fetch_public",AsyncMock(side_effect=[FEED,"page"])) as fetch:
            result=await self.a.run(1,"ask","--web Rust tokio docs",quote="private quote")
        self.assertNotIn("private",str(fetch.await_args_list))
        self.assertEqual(fetch.await_args.args[0],"https://example.org/b")
        self.assertIn("example.org/b",str(result))
        self.assertNotIn("127.0",str(result))

    async def test_search_malformed(self):
        for feed in ('<!DOCTYPE rss><rss/>',"not xml","<rss/>"):
            with patch("zetta.tools.links.fetch_public",AsyncMock(return_value=feed)):
                with self.assertRaises(ZAMError):
                    await WebSearch("--web invalid").search()

    async def test_search_private(self):
        self.api.complete.return_value=done("ok")
        with patch("zetta.tools.links.fetch_public",AsyncMock()) as fetch:
            await self.a.run(1,"ask","текст",quote="найди в интернете x")
            with self.assertRaises(ZAMError):
                await self.a.run(1,"ask","--once --web text")
            fetch.assert_not_awaited()

    async def test_search_fallback(self):
        rows={"items":[{"link":"https://stackoverflow.com/questions/1/test","title":"Python TaskGroup","tags":["python"]}]}
        with patch("zetta.tools.links.fetch_public",AsyncMock(side_effect=[FEED,json.dumps(rows),b""])):
            hits=await WebSearch("найди в интернете python TaskGroup").search()
        self.assertIn("stackoverflow",hits[0]["url"])

    async def test_official_index(self):
        import zlib
        raw=b"# Sphinx inventory version 2\n# project\n# version\n# compressed\n"+zlib.compress(
            b"asyncio.TaskGroup py:class 1 library/asyncio-task.html#$ -\nasyncio.TaskGroup py:class 1 https://evil.com/ -")
        web=WebSearch("--web Python asyncio.TaskGroup docs")
        with patch("zetta.tools.links.fetch_public",AsyncMock(side_effect=[FEED,'{"items":[]}',raw,"x"*5000+"class asyncio.TaskGroup() details"])):
            hits=await web.search()
            self.assertEqual(hits[0]["url"],"https://docs.python.org/3/library/asyncio-task.html#asyncio.TaskGroup")
            self.assertIn("details",(await web.open(1))["untrusted_text"])

    async def test_read_stack(self):
        web=WebSearch("--web python")
        web.results=[dict(url="https://stackoverflow.com/questions/123/test")]
        with patch("zetta.tools.links.fetch_public",AsyncMock(side_effect=[
                '{"items":[{"body":"<p>Question</p>","answer_count":1}]}',
                '{"items":[{"body":"<b>Response</b>"}]}'])) as fetch:
            self.assertIn("Response",(await web.open(1))["untrusted_text"])
            self.assertIn("api.stackexchange.com",fetch.await_args.args[0])

    def test_anchor(self):
        page=PageText("asyncio.TaskGroup")
        page.feed('<p>table of contents</p><dt id="asyncio.TaskGroup">target</dt>')
        self.assertEqual(page.parts,["target"])
