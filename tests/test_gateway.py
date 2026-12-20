import asyncio
from functools import partial
import json
import tempfile
import unittest
import uuid
from unittest.mock import AsyncMock, patch

from zam_gateway import Gateway, GatewayError, parse_reply, MODEL
from zetta.core import Agent


class GatewayChecks(unittest.IsolatedAsyncioTestCase):
    def test_nonce_and_permissions(self):
        for raw in ('{"id":"old","answer":"leak"}',
                    '{"id":"x","tool":"shell","arguments":{}}',
                    '{"id":"x","answer":"ok","tool":"read_document"}'):
            with self.assertRaises(GatewayError):
                parse_reply(raw,"x",[])
        tools=[{"function":{"name":"read_document"}}]
        msg=parse_reply('{"id":"x","tool":"read_document","arguments":{"id":"d1","offset":0}}',"x",tools)
        self.assertEqual(json.loads(msg["tool_calls"][0]["function"]["arguments"])["id"],"d1")

    async def test_partition(self):
        api=AsyncMock()
        api.live=True
        api.complete.return_value={"choices":[{"message":{"content":"OK"}}]}
        agent=Agent(api)
        self.addCleanup(agent.close)
        async def ask(scope):
            await agent.run(scope,"ask","test")
            payload=api.complete.await_args.args[0]
            self.assertEqual(payload["model"],MODEL)
            return payload["user"]
        first=await ask(1)
        self.assertEqual(first,await ask(1))
        self.assertNotEqual(first,await ask(2))
        await agent.run(1,"clear")
        self.assertNotEqual(first,await ask(1))

    async def test_busy_and_resume(self):
        with tempfile.TemporaryDirectory() as folder:
            gw=Gateway(folder)
            cid=str(uuid.uuid4())
            gw.save("a",cid)
            self.assertEqual(Gateway(folder).resume("a"),cid)
            self.assertIsNone(gw.resume("b"))
            async with gw.lock:
                with self.assertRaises(GatewayError) as err:
                    await gw.complete({})
                self.assertEqual(err.exception.code,409)

    async def test_timeout_without_retry(self):
        with tempfile.TemporaryDirectory() as folder:
            gw=Gateway(folder)
            with patch.object(gw,"exchange",side_effect=asyncio.TimeoutError) as exchange:
                with self.assertRaises(GatewayError) as err:
                    await gw.complete({})
                self.assertEqual(err.exception.code,504)
                exchange.assert_awaited_once()

    async def test_continuation_is_not_command(self):
        from zetta.core.delivery import deliver
        msg=AsyncMock()
        msg.out=True
        await deliver(msg,{"delivery":"edit","messages":[{"type":"text","content":"a"*4000+".ping"}]})
        self.assertEqual(msg.reply.await_args.args[0],"↳ .ping")

    async def test_missing_conversation_before_send(self):
        import hashlib
        key = hashlib.sha256(b"scope").hexdigest()
        old, new, other = (str(uuid.uuid4()) for _ in range(3))
        packets = []

        async def submit(client, endpoint, active, model, prompt):
            self.assertEqual(active, new)
            packets.append(prompt)

        async def response(self_http):
            if self_http.status == 404:
                return b'{"code":"not_found"}'
            nonce = json.loads(packets[-1].splitlines()[-1])["id"]
            answer = json.dumps({"id":nonce, "answer":"ok"})
            return json.dumps({"status":"CASCADE_RUN_STATUS_IDLE","numTotalSteps":len(packets),
                               "trajectory":{"steps":[{"type":"planner","plannerResponse":{"response":answer}}]}})

        with tempfile.TemporaryDirectory() as folder, patch("zam_gateway.hub",return_value=("url","token")), \
                patch("zam_gateway.get_model",AsyncMock()), patch("zam_gateway.start",AsyncMock(return_value=new)) as start, \
                patch("zam_gateway.submit",submit), patch("zam_gateway.asyncio.sleep",AsyncMock()), \
                patch("zam_gateway.aiohttp.ClientSession.post") as post:
            gw = Gateway(folder)
            gw.save(key,old)
            gw.save("other",other)
            replies = []
            for status in (404,200,200,200):
                r = AsyncMock(status=status)
                r.read = partial(response,r)
                replies.append(r)
            post.return_value.__aenter__.side_effect = replies
            for _ in range(2):
                await Gateway(folder).complete({"user":"scope","messages":[]})
            start.assert_awaited_once()
            self.assertEqual(gw.resume(key),new)
            self.assertEqual(gw.resume("other"),other)
            self.assertEqual([p.startswith(gw.rules) for p in packets],[True,False])

    async def test_no_replacement_on_ambiguous_error_or_after_send(self):
        import hashlib
        key = hashlib.sha256(b"scope").hexdigest()
        cid = str(uuid.uuid4())
        for status, payload, sent in [(403,b'{}',False),(503,b'{}',False),(404,b'HTML',False),
                                      (404,b'{"code":"not_found"}',True)]:
            with self.subTest(status=status,sent=sent), tempfile.TemporaryDirectory() as folder, \
                    patch("zam_gateway.hub",return_value=("url","token")), patch("zam_gateway.get_model",AsyncMock()), \
                    patch("zam_gateway.start",AsyncMock()) as start, patch("zam_gateway.submit",AsyncMock()) as submit, \
                    patch("zam_gateway.asyncio.sleep",AsyncMock()), patch("zam_gateway.aiohttp.ClientSession.post") as post:
                gw = Gateway(folder)
                gw.save(key,cid)
                idle = AsyncMock(status=200)
                idle.read.return_value = b'{"status":"CASCADE_RUN_STATUS_IDLE","numTotalSteps":2}'
                error = AsyncMock(status=status)
                error.read.return_value = payload
                post.return_value.__aenter__.side_effect = [idle,error] if sent else [error]
                with self.assertRaises(GatewayError):
                    await gw.complete({"user":"scope","messages":[]})
                start.assert_not_awaited()
                self.assertEqual(submit.await_count,int(sent))
                self.assertEqual(gw.resume(key),cid)
