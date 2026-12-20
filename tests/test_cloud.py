import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock,patch

from aiohttp import web
from server import create_app
from zam_gateway import Gateway,MODEL,partial_answer
from zetta.core.agent import Agent
from zetta.providers.catalog import ENDPOINTS,provider_credentials,rate_notice
from zetta.providers.local import LocalProvider,ZAMError
from zetta.providers.openai_compatible import CloudProvider
from zetta.providers.anthropic import anthropic_body


def event(data):
    return b"data: "+json.dumps(data,ensure_ascii=False).encode()+b"\n\n"


def delta(**pieces):
    return event({"choices":[{"delta":pieces}]})


class TestCloud(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"db"
        self.agent=Agent(LocalProvider(),self.path)
        self.addCleanup(self.agent.close)
        self.requests=[]
        self.hold=asyncio.Event()
        self.started=asyncio.Event()
        self.addCleanup(self.hold.set)
        async def mock(request):
            body=await request.json()
            self.requests.append((request.path,request.headers,body))
            if body["model"]=="redirect":
                raise web.HTTPFound("/other")
            if body["model"]=="limit":
                return web.Response(status=429,text="SECRET")
            if body["model"]=="slow":
                self.started.set()
                await self.hold.wait()
                return web.Response()
            if body["model"]=="broken":
                data=delta(content="unfinished")
            elif body["model"]=="failure":
                data=delta(content="partial")+event({"error":{"message":"SECRET"}})
            elif request.path=="/anthropic":
                data=event({"type":"content_block_delta","delta":{"type":"text_delta","text":"Привет"}})+event({"type":"message_stop"})
            elif body["model"]=="tools" and body["messages"][-1]["role"]=="user":
                data=delta(tool_calls=[{"index":0,"id":"a","function":{"name":"read_document","arguments":'{"id":"d1",'}}])
                data+=delta(tool_calls=[{"index":0,"function":{"arguments":'"offset":0}'}}])+b"data: [DONE]\n\n"
            else:
                data=b": keepalive\n\n"+delta(content="При")+delta(content="вет")+b"data: [DONE]\n\n"
            response=web.StreamResponse(headers={"Content-Type":"text/event-stream"})
            await response.prepare(request)
            for i in range(0,len(data),7):
                await response.write(data[i:i+7])
            return response
        app=web.Application()
        app.router.add_post("/{vendor}",mock)
        port=await self.listen(app)
        stub=patch("zetta.providers.openai_compatible.provider_credentials",
                   side_effect=lambda v:(f"http://127.0.0.1:{port}/"+v,"SECRET-"+v))
        stub.start()
        self.addCleanup(stub.stop)

    async def listen(self,app):
        runner=web.AppRunner(app,access_log=None,handler_cancellation=True)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        await web.TCPSite(runner,"127.0.0.1",0).start()
        return runner.addresses[0][1]

    async def test_six_protocols(self):
        for v in ENDPOINTS:
            preview=AsyncMock()
            response=await CloudProvider(v+":test",preview).complete({"messages":[{"role":"system","content":"rule"},{"role":"user","content":"test"}],"user":"internal","zam_source":{"id":123}})
            self.assertEqual(response["choices"][0]["message"]["content"],"Привет")
            preview.assert_awaited_with("Привет")
            path,h,b=self.requests[-1]
            self.assertEqual(path,"/"+v)
            self.assertTrue(b["stream"])
            self.assertNotIn("user",b)
            self.assertNotIn("zam_source",b)
            if v=="anthropic":
                self.assertEqual(h["x-api-key"],"SECRET-anthropic")
                self.assertEqual(b["system"],"rule")
                self.assertNotIn("Authorization",h)
            else:
                self.assertEqual(h["Authorization"],"Bearer SECRET-"+v)
                self.assertNotIn("x-api-key",h)

    async def test_malformed_and_redirect(self):
        for model in ("redirect","broken","failure","limit"):
            with self.assertRaises(ZAMError) as exc:
                await CloudProvider("openai:"+model).complete({"messages":[]})
            self.assertNotIn("SECRET",str(exc.exception))
        self.assertEqual(len(self.requests),4)

    async def test_cancel_during_http(self):
        task=asyncio.create_task(CloudProvider("openai:slow").complete({"messages":[]}))
        await asyncio.wait_for(self.started.wait(),3)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.hold.set()
        self.assertEqual(len(self.requests),1)

    async def test_catalog(self):
        c=self.agent.catalog
        self.assertEqual(c.add("openai:shared"),1)
        self.assertEqual(c.add("openai:shared"),1)
        self.assertEqual(c.add("openrouter:shared"),2)
        with self.assertRaises(ZAMError):
            c.resolve("shared")
        for name in ("99","sk-token","unknown", "http:vendor"):
            with self.assertRaises(ZAMError):
                c.resolve(name)
        for name,v in (("gpt-test","openai"),("claude-test","anthropic"),("qwen3","qwen"),("a/b","openrouter"),("gemini-test","google"),("deepseek-test","deepseek")):
            self.assertEqual(c.resolve(name),(v+":"+name,False))
        self.assertIn("неизвестна",rate_notice("openai:unknown"))
        other=Agent(LocalProvider(),self.path)
        self.addCleanup(other.close)
        self.assertEqual(other.catalog.resolve("2"),("openrouter:shared",True))

    async def test_routing_and_quote(self):
        a=self.agent
        a.provider=AsyncMock()
        a.provider.live=True
        a.provider.models.return_value=[MODEL]
        a.catalog.add("openai:test")
        a.catalog.add("anthropic:other")
        await a.run(1,"model","1")
        await a.run(1,"route","translate 2")
        await a.run(1,"ask","--model 2 why","quote",source={"reply_to":{"author":"Alex"},"chat_title":"Dev"})
        user=json.loads(self.requests[-1][2]["messages"][-1]["content"])
        self.assertEqual(user,{"chat":{"chat_title":"Dev"},"reply_to":{"author":"Alex","text":"quote"},"instruction":"why"})
        await a.run(1,"ask","next")
        await a.run(1,"translate","fr","test")
        self.assertEqual([x[0] for x in self.requests],["/anthropic","/openai","/anthropic"])
        with self.assertRaises(ZAMError):
            await a.run(1,"ask","--model gpt-not-saved test")
        self.assertEqual(len(self.requests),3)

    async def test_fragmented_tools(self):
        a=self.agent
        a.provider=AsyncMock()
        a.provider.models.return_value=[]
        a.catalog.add("openai:tools")
        path=self.path.parent/"note.txt"
        path.write_text("not in first packet")
        await a.run(1,"ask","--model 1 read",paths=[path])
        self.assertNotIn("not in first packet",str(self.requests[0]))
        self.assertIn("not in first packet",str(self.requests[1]))
        converted=anthropic_body(self.requests[1][2])
        self.assertEqual(converted["messages"][-1]["content"][0]["type"],"tool_result")

    async def test_load(self):
        results=await asyncio.gather(*(CloudProvider("openai:test").complete({"messages":[]}) for _ in range(64)))
        self.assertEqual(len(results),64)
        self.assertEqual(len(self.requests),64)

    async def test_gateway_cancel(self):
        gateway=Gateway(self.tmp.name)
        started=asyncio.Event()
        async def submitted(*args):
            started.set()
            await self.hold.wait()
        with patch("zam_gateway.hub",return_value=None),patch("zam_gateway.get_model",AsyncMock()),patch("zam_gateway.start",AsyncMock(return_value="isolated")),patch("zam_gateway.submit",submitted),patch("zam_gateway.rpc",AsyncMock()) as rpc:
            task=asyncio.create_task(gateway.complete({"messages":[]}))
            await asyncio.wait_for(started.wait(),3)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertEqual(rpc.await_args.args[-2:],
                ("CancelCascadeInvocation",{"cascadeId":"isolated","killBackgroundTasks":False}))

    async def test_local_stream(self):
        class Fake:
            async def complete(self,body,preview):
                await preview("Начало")
                return {"content":"Конец"}
        port=await self.listen(create_app("test",Fake()))
        preview=AsyncMock()
        response=await LocalProvider(port,"test").request("/chat/completions",{"model":MODEL,"messages":[{"role":"user","content":"test"}]},preview=preview)
        preview.assert_awaited_once_with("Начало")
        self.assertEqual(response["choices"][0]["message"]["content"],"Конец")
        self.assertEqual(partial_answer('{"id":"a","answer":"Hi',"a"),"Hi")
        self.assertFalse(partial_answer('{"id":"a","tool":"read_document',"a"))
        self.assertFalse(partial_answer('{"id":"b","answer":"Hi',"a"))

    def test_keys(self):
        with patch("pathlib.Path.home",return_value=self.path.parent),patch.dict(os.environ,{},clear=True):
            path=self.path.parent/".config/zam/providers.json"
            path.parent.mkdir(parents=True)
            path.write_text('{"openai":"test-secret"}')
            path.chmod(0o644)
            with self.assertRaises(ZAMError):
                provider_credentials("openai")
            path.chmod(0o600)
            self.assertEqual(provider_credentials("openai")[1],"test-secret")
            with self.assertRaises(ZAMError):
                provider_credentials("google")

    async def test_reuse_after_upgrade_and_restart(self):
        import hashlib,uuid
        gw=Gateway(self.tmp.name)
        key=hashlib.sha256(b"scope").hexdigest()
        cid=str(uuid.uuid4())
        gw.state.write_text(json.dumps({"partition":key,"id":cid,"version":"earlier"}))
        packets=[]
        async def submit(client,endpoint,active,model,prompt):
            self.assertEqual(active,cid)
            packets.append(prompt)
        counter=0
        async def trajectory(*args):
            nonlocal counter
            counter+=1
            latest=json.loads(packets[-1].splitlines()[-1])["id"] if packets else "empty"
            return {"status":"CASCADE_RUN_STATUS_IDLE","numTotalSteps":counter,
                    "trajectory":{"steps":[{"type":"planner","plannerResponse":{
                        "response":json.dumps({"id":latest,"answer":"ok"})}}]}}
        with patch("zam_gateway.hub",return_value=None),patch("zam_gateway.get_model",AsyncMock()),patch("zam_gateway.start",AsyncMock()) as start,patch("zam_gateway.submit",submit),patch("zam_gateway.rpc",trajectory),patch("zam_gateway.asyncio.sleep",AsyncMock()):
            for _ in range(3):
                await Gateway(self.tmp.name).complete({"user":"scope","messages":[]})
            start.assert_not_awaited()
        self.assertTrue(packets[0].startswith(gw.rules))
        self.assertFalse(any(gw.rules in p for p in packets[1:]))
        for i in range(150):
            gw.save(str(i),str(uuid.uuid4()),ephemeral=True)
        self.assertEqual(gw.resume(key),cid)
        self.assertEqual(len(gw.sessions()),33)

    def test_kde_key_manager(self):
        from scripts import zam_keys
        with patch("pathlib.Path.home",return_value=self.path.parent),patch.dict(os.environ,{},clear=True):
            old=os.umask(0o077)
            try:
                with patch.object(zam_keys,"dialog",side_effect=["openai","synthetic-key",""]):
                    zam_keys.main()
                self.assertEqual(provider_credentials("openai")[1],"synthetic-key")
                with patch.object(zam_keys,"dialog",side_effect=["openai",SystemExit]):
                    with self.assertRaises(SystemExit):
                        zam_keys.main()
                self.assertEqual(provider_credentials("openai")[1],"synthetic-key")
            finally:
                os.umask(old)

    async def test_loopback_cancel(self):
        started=asyncio.Event()
        cancelled=asyncio.Event()
        class Fake:
            async def complete(self,body,preview):
                started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()
        port=await self.listen(create_app("test",Fake()))
        task=asyncio.create_task(LocalProvider(port,"test").request("/chat/completions",
            {"model":MODEL,"messages":[{"role":"user","content":"test"}]},preview=AsyncMock()))
        await asyncio.wait_for(started.wait(),3)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        await asyncio.wait_for(cancelled.wait(),3)

    async def test_anthropic_tools(self):
        from zetta.providers.openai_compatible import sse_message
        async def frames():
            yield event({"type":"content_block_start","content_block":{"type":"tool_use","id":"abc","name":"load_skill"}})
            for part in ('{"name"',':"pdf"}'):
                yield event({"type":"content_block_delta","delta":{"type":"input_json_delta","partial_json":part}})
            yield event({"type":"message_stop"})
        result=await sse_message(frames(),True,None)
        args=result["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"]
        self.assertEqual(json.loads(args),{"name":"pdf"})
