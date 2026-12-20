import json
import tempfile
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zam_gateway import Gateway, GatewayError, parse_reply, MODEL
from zetta.core.agent import Agent
from zetta.core.delivery import deliver
from zetta.providers.local import ZAMError


class DeliveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.api=AsyncMock()
        self.api.live=True
        self.api.models.return_value=[MODEL,"alternative"]
        self.agent=Agent(self.api)
        self.addCleanup(self.agent.close)
        self.message=SimpleNamespace(out=True, edit=AsyncMock(), reply=AsyncMock(), respond=AsyncMock())
        self.answer={"content":"OK","delivery":"reply","target":"current"}
        self.api.complete.return_value={"choices":[{"message":self.answer}]}

    def payload(self):
        return self.api.complete.await_args.args[0]

    async def test_modes(self):
        for mode in ("edit","send","reply"):
            obj={"id":"x","answer":"test","delivery":mode,"target":"current"}
            msg=parse_reply(json.dumps(obj),"x",[])
            self.answer.update(msg)
            await self.agent.run(1,"ask","hello",source={"chat_title":"Test"},dispatch=lambda p:deliver(self.message,p,topic=9))
            self.assertEqual(self.payload()["zam_source"],{"chat_title":"Test"})
        self.message.reply.assert_awaited_once()
        self.message.edit.assert_awaited_once()
        self.message.respond.assert_awaited_once()
        self.assertEqual(self.message.respond.await_args.kwargs["reply_to"],9)
        self.message.out=False
        await deliver(self.message,{"delivery":"edit","messages":[{"type":"text","content":"ok"}]})
        self.assertEqual(self.message.reply.await_count,2)

    async def test_invalid_target(self):
        for extra in ({"target":"elsewhere"},{"chat_id":123},{"delivery":"bot"}):
            with self.assertRaises(GatewayError):
                parse_reply(json.dumps(dict(id="x",answer="bad",**extra)),"x",[])
        self.answer["target"]="elsewhere"
        dispatch=AsyncMock()
        with self.assertRaises(ZAMError):
            await self.agent.run(1,"ask","hello",dispatch=dispatch)
        dispatch.assert_not_awaited()

    async def test_unconfirmed(self):
        with self.assertRaises(ZAMError):
            await self.agent.run(1,"ask","lost",dispatch=AsyncMock(side_effect=OSError))
        self.assertFalse(self.agent.memory.recent("1","main",0))

    async def test_once_and_override(self):
        self.api.complete.return_value={"choices":[{"message":{"tool_calls":[
            {"function":{"name":"save_profile","arguments":json.dumps({"profile":"private"})}}]}}]}
        await self.agent.run(1,"remember","private")
        self.api.complete.return_value={"choices":[{"message":self.answer}]}
        await self.agent.run(1,"ask","first")
        key=self.payload()["user"]
        await self.agent.run(1,"ask","--once --model alternative temporary")
        self.assertNotEqual(key,self.payload()["user"])
        self.assertEqual(self.payload()["messages"],[{"role":"user","content":"temporary"}])
        self.assertEqual(self.payload()["model"],"alternative")
        await self.agent.run(1,"translate","RU","other")
        self.assertNotEqual(key,self.payload()["user"])
        await self.agent.run(1,"ask","last")
        self.assertEqual(key,self.payload()["user"])
        self.assertEqual(self.payload()["model"],MODEL)
        self.assertNotIn("temporary",str(self.payload()))
        with self.assertRaises(ZAMError):
            await self.agent.run(1,"ask","--model unknown hi")

    async def test_failed_first_turn(self):
        self.api.complete.side_effect=ZAMError("timeout")
        with self.assertRaises(ZAMError):
            await self.agent.run(1,"ask","first")
        key=self.payload()["user"]
        self.api.complete.side_effect=None
        await self.agent.run(1,"ask","next")
        self.assertEqual(self.payload()["user"],key)

    def test_switch_and_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            gw=Gateway(folder)
            key=str(uuid.uuid4())
            gw.state.write_text(json.dumps(dict(partition="a",id=key,version=gw.version)))
            gw.save("b",str(uuid.uuid4()))
            self.assertEqual(Gateway(folder).resume("a"),key)
