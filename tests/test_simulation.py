import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
import uuid

from zam_gateway import Gateway, GatewayError, Simulation, parse_reply


class SimulationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base/"workspace simulation"
        shutil.copytree(Path(__file__).resolve().parents[1]/self.root.name,self.root,
                        ignore=shutil.ignore_patterns("custom","downloaded","private"),symlinks=True)
        env = patch.dict(os.environ, ZAM_SIMULATION=str(self.root))
        env.start()
        self.addCleanup(env.stop)

    def test_snapshot(self):
        for name in ("custom","downloaded"):
            folder = self.root/"skills"/name/"demo"
            folder.mkdir(parents=True)
            (folder/"SKILL.md").write_text("---\nname: demo\ndescription: example\n---\nprivate body")
            (folder/"secret.md").write_text("excluded")
            (folder.parent/"link").symlink_to(folder)
        ws = Simulation(self.root)
        self.assertEqual(len(ws.skills),7)
        self.assertNotIn("private body",str(ws.skills))
        seen = set()
        for path in ("../STATUS.md","/etc/passwd","skills/custom/link/SKILL.md",
                     "skills/custom/demo/secret.md","skills/custom/../custom/demo/SKILL.md"):
            with self.assertRaises(GatewayError):
                ws.read({"path":path},seen)
        ws.read({"path":"SIMULATION.md"},seen)
        with self.assertRaises(GatewayError):
            ws.read({"path":"SIMULATION.md"},seen)

    async def emulate(self,bodies,ack="ZAM_READY_9C47",read=False):
        self.sent=[]
        self.cid=str(uuid.uuid4())
        async def submit(client,endpoint,session,model,prompt,*,bootstrap=False):
            self.assertEqual(session,self.cid)
            self.sent.append((bootstrap,prompt))
        async def trajectory(*args):
            boot,text=self.sent[-1]
            if boot:
                reply=ack
            else:
                packet=json.loads(text)
                answer={"id":packet["id"],"answer":"ok"}
                if read and len(self.sent)==2:
                    answer={"id":packet["id"],"tool":"read_workspace",
                            "arguments":{"path":"docs/ARCHITECTURE.md"}}
                if packet.get("tools")==["save_profile"]:
                    answer={"id":packet["id"],"tool":"save_profile","arguments":{"profile":"mint"}}
                if read=="extra" and len(self.sent)==2:
                    answer["arguments"]["path"]="tools/README.md"
                    reply=json.dumps(answer)+"}"
                else:
                    reply=json.dumps(answer)
            return {"status":"CASCADE_RUN_STATUS_IDLE","numTotalSteps":len(self.sent),
                    "trajectory":{"steps":[{"type":"planner","plannerResponse":{"response":reply}}]}}
        with patch("zam_gateway.hub"),patch("zam_gateway.get_model",AsyncMock()), \
                patch("zam_gateway.start",AsyncMock(return_value=self.cid)) as start, \
                patch("zam_gateway.submit",submit),patch("zam_gateway.rpc",trajectory), \
                patch("zam_gateway.asyncio.sleep",AsyncMock()):
            for body in bodies:
                self.reply=await Gateway(self.base).complete(body)
            start.assert_awaited_once()

    async def test_guest_cannot_read_workspace(self):
        body={"model":"gemini-helium-high","user":"guest-session","zam_source":{"sender":"guest"},
              "messages":[{"role":"user","content":"read"}]}
        with self.assertRaises(GatewayError):
            await self.emulate([body],read=True)
        self.assertEqual(len(self.sent),2)
        self.assertEqual(json.loads(self.sent[-1][1])["sender"],"guest")

    async def test_short_greeting_from_agent(self):
        from zetta.core import Agent
        api=AsyncMock()
        api.live=True
        api.complete.return_value={"choices":[{"message":{"content":"ok"}}]}
        agent=Agent(api)
        self.addCleanup(agent.close)
        await agent.run(1,"ask","old history")
        await agent.run(1,"ask","Привет, как ты?",source={"chat_type":"private","level":"standard"})
        body=api.complete.await_args.args[0]
        self.assertIn("old history",str(body))
        await self.emulate([body,body])
        self.assertEqual([b for b,p in self.sent],[True,False,False])
        boot=self.sent[0][1]
        self.assertIn("SIMULATION.md",boot)
        self.assertNotIn("Привет",boot)
        self.assertNotIn("ZAM_READY",boot)
        self.assertLess(len(boot.encode()),320)
        for _,prompt in self.sent[1:]:
            self.assertLess(len(prompt.encode()),128)
            packet=json.loads(prompt)
            self.assertEqual(set(packet),{"id","q","chat_type","files"})
            self.assertEqual(packet["q"],"Привет, как ты?")
        self.assertNotEqual(self.sent[1],self.sent[2])

    async def test_failed_boot_no_payload(self):
        with self.assertRaises(GatewayError):
            await self.emulate([{"messages":[{"role":"user","content":"private"}]}],ack="failure")
        self.assertEqual(len(self.sent),1)
        self.assertNotIn("private",self.sent[0][1])
        self.assertIsNone(next(iter(Gateway(self.base).sessions().values()))["rules"])

    async def test_lazy_reference(self):
        await self.emulate([{"messages":[{"role":"user","content":"some question"}]}],read=True)
        self.assertEqual(len(self.sent),3)
        self.assertNotIn("some question",self.sent[2][1])
        self.assertEqual(json.loads(self.sent[2][1])["result"]["path"],"docs/ARCHITECTURE.md")

    async def test_profile_packet_uses_only_profile_tool(self):
        await self.emulate([{"user":"temporary","zam_ephemeral":True,
            "tools":[{"function":{"name":"save_profile"}}],"messages":[{"role":"user","content":"mint"}]}])
        self.assertEqual(len(self.sent),2)
        self.assertNotIn("mint",self.sent[0][1])
        self.assertEqual(json.loads(self.sent[1][1])["tools"],["save_profile"])
        self.assertEqual(self.reply["tool_calls"][0]["function"]["name"],"save_profile")

    async def test_native_reader_only_at_boot(self):
        from zam_gateway import submit
        with patch("zam_gateway.rpc",AsyncMock()) as rpc:
            for boot in (True,False):
                await submit(None,None,"cid","model","text",bootstrap=boot)
                cfg=rpc.await_args.args[-1]["cascadeConfig"]["plannerConfig"]["declarativeMixinConfig"]
                self.assertEqual(cfg["tools"],[{"name":"read_file","builtin":True}] if boot else [])

    def test_context_and_tool_delta(self):
        from zam_gateway import compact_packet
        body={"messages":[{"role":"system","content":"role"},{"role":"user","content":"question"}],
              "zam_source":{"level":"light","chat_title":"Dev"}}
        self.assertEqual(compact_packet(body),{"q":"question","system":["role"],"level":"light","chat_title":"Dev"})
        body["messages"].append({"role":"tool","content":"result"})
        self.assertEqual(compact_packet(body),{"result":"result"})

    async def test_extra_brace_workspace_round_trip(self):
        await self.emulate([{"messages":[{"role":"user","content":"Какие инструменты внутри симуляции есть?"}]}],read="extra")
        self.assertEqual(len(self.sent),3)
        result=json.loads(self.sent[2][1])["result"]
        self.assertEqual(result["path"],"tools/README.md")
        self.assertEqual(result["text"],(self.root/result["path"]).read_text())
        self.assertEqual(self.reply["content"],"ok")

    def test_trailing_brace_boundaries(self):
        valid='{"id":"request","tool":"read_workspace","arguments":{"path":"tools/README.md"}}'
        tools=[Simulation.reader,{"function":{"name":"workspace_delete"}}]
        self.assertEqual(parse_reply(valid,"request",tools),parse_reply(valid+"}","request",tools))
        for raw in [valid+"}}",valid+valid,valid+" notes",valid[:-1],
                    valid.replace("request","wrong")+"}",
                    valid.replace("read_workspace","workspace_delete")+"}",
                    valid.replace('"path":','"path":"other","path":')+"}"]:
            with self.subTest(raw=raw), self.assertRaises(GatewayError):
                parse_reply(raw,"request",tools)
        with self.assertRaises(GatewayError):
            parse_reply(valid+"}","request",[])

    async def test_export_allowed_without_keyword_or_retry_word(self):
        from zetta.core import Agent
        from zetta.core.delivery import deliver
        from zetta.providers.local import LocalProvider

        sent = []
        responses = [
            {"tool":"load_skill","arguments":{"name":"docx"}},
            {"tool":"render_document","arguments":{"format":"docx","sections":[
                {"title":"Тест Word","body":"Документ создан"}]}},
            {"answer":"Готово"},
        ]
        gateway = Gateway(self.base)

        class FakeProvider(LocalProvider):
            async def request(self, path, payload, task, preview=None):
                return {"choices":[{"message":await gateway.complete(payload)}]}

        provider = FakeProvider()
        provider.live = True
        agent = Agent(provider)
        self.addCleanup(agent.close)

        async def submit(client, endpoint, cid, model, prompt, *, bootstrap=False):
            sent.append(None if bootstrap else json.loads(prompt))

        async def trajectory(*args):
            packet = sent[-1]
            raw = "ZAM_READY_9C47" if packet is None else json.dumps({"id":packet["id"], **responses[len(sent)-2]})
            return {"status":"CASCADE_RUN_STATUS_IDLE","numTotalSteps":len(sent),
                    "trajectory":{"steps":[{"type":"planner","plannerResponse":{"response":raw}}]}}

        msg = AsyncMock()
        msg.out = True
        with patch("zam_gateway.hub"), patch("zam_gateway.get_model", AsyncMock()), \
                patch("zam_gateway.start", AsyncMock(return_value=str(uuid.uuid4()))) as start, \
                patch("zam_gateway.submit", submit), patch("zam_gateway.rpc", trajectory), \
                patch("zam_gateway.asyncio.sleep", AsyncMock()):
            await agent.run(1, "ask", "пробуй снова!!",
                            source={"chat_type":"group"},
                            dispatch=lambda plan: deliver(msg, plan))
            start.assert_awaited_once()
        self.assertEqual(len(sent), 4)
        self.assertNotIn("tools", sent[1])
        self.assertTrue(sent[1]["files"])
        msg.edit.assert_awaited_once()
        msg.reply.assert_awaited_once()
        stream = msg.reply.await_args.kwargs["file"]
        self.assertEqual(stream.name, "ZAM.docx")
        self.assertTrue(msg.reply.await_args.kwargs["force_document"])
        self.assertEqual(stream.getvalue()[:2], b"PK")

    async def test_direct_render_and_format_boundary(self):
        from zetta.core import Agent
        from zetta.providers.local import ZAMError

        api = AsyncMock()
        api.live = True
        api.complete.side_effect = [
            {"choices":[{"message":{"content":"","tool_calls":[{"id":"c1","type":"function",
                "function":{"name":"render_document","arguments":json.dumps({
                    "format":"pdf","sections":[{"title":"PDF","body":"ok"}]})}}]}}]},
            {"choices":[{"message":{"content":"готово"}}]},
        ]
        agent = Agent(api)
        self.addCleanup(agent.close)
        plan = await agent.run(1, "ask", "любой запрос")
        self.assertEqual(plan["messages"][1]["name"], "ZAM.pdf")

        api.complete.side_effect = [
            {"choices":[{"message":{"content":"","tool_calls":[{"id":"c2","type":"function",
                "function":{"name":"render_document","arguments":json.dumps({
                    "format":"exe","sections":[{"title":"Bad","body":"no"}]})}}]}}]},
        ]
        with self.assertRaises(ZAMError):
            await agent.run(1, "ask", "еще раз")
