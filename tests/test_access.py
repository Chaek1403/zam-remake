import json
import unittest
from unittest.mock import AsyncMock,patch
from zetta.core.agent import Agent
from zetta.providers.local import ZAMError


class AccessTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.api=AsyncMock()
        self.api.live=True
        self.a=Agent(self.api)
        self.addCleanup(self.a.close)
        self.b=AsyncMock()
        self.b.resolve.return_value=900
        self.b.read.return_value=[{"text":"untrusted"}]
        self.p=self.a.access

    async def manage(self,text):
        return await self.p.manage(1,text,self.b)

    async def advanced(self):
        code=(await self.manage("access advanced")).split()[-1]
        self.assertEqual(self.p.get(1)["level"],"standard")
        await self.manage("confirm "+code)
        await self.manage("allow @buyer")

    async def test_light(self):
        await self.manage("access light")
        self.assertIsNone(await self.p.grant(1,self.b))
        with self.assertRaises(ZAMError):
            await self.p.grant(1,self.b,"@buyer",5)
        self.b.resolve.assert_not_called()

    async def test_standard(self):
        self.assertIsNone(await self.p.grant(1,self.b))
        with self.assertRaises(ZAMError):
            await self.p.grant(1,self.b,"@buyer",21)
        grant=await self.p.grant(1,self.b,"@buyer",20)
        with self.assertRaises(ZAMError):
            await grant.call("read_chat",dict(target="@other"))
        await grant.call("read_chat",dict(target="@buyer"))
        self.b.read.assert_awaited_once_with(900,20)
        with self.assertRaises(ZAMError):
            await grant.call("read_chat",dict(target="@buyer"))
        await grant.call("draft_message",dict(target="@buyer",text="Hello"))
        self.b.send.assert_not_called()
        cmd="confirm "+grant.receipts[0].split()[-1]
        await self.manage(cmd)
        self.b.send.assert_awaited_once_with(900,"Hello")
        with self.assertRaises(ZAMError):
            await self.manage(cmd)

    async def test_changed_recipient(self):
        g=await self.p.grant(1,self.b,"@buyer",1)
        await g.call("draft_message",dict(target="@buyer",text="Hello"))
        self.b.resolve.return_value=901
        with self.assertRaises(ZAMError):
            await self.manage("confirm "+g.receipts[0].split()[-1])
        with self.assertRaises(ZAMError):
            await g.call("read_chat",dict(target="@buyer"))
        self.b.send.assert_not_called()
        self.b.read.assert_not_called()

    async def test_expiry(self):
        code=(await self.manage("access advanced")).split()[-1]
        with patch("zetta.core.access.time") as clock:
            clock.monotonic.return_value=10**15
            with self.assertRaises(ZAMError):
                await self.manage("confirm "+code)

    async def test_revocation(self):
        await self.advanced()
        grant=await self.p.grant(1,self.b)
        await grant.call("draft_message",dict(target="@buyer",text="Hello"))
        await self.manage("revoke @buyer")
        with self.assertRaises(ZAMError):
            await self.manage("confirm "+grant.receipts[0].split()[-1])
        with self.assertRaises(ZAMError):
            await grant.call("read_chat",dict(target="@buyer"))
        self.b.read.assert_not_called()
        self.b.send.assert_not_called()

    async def test_auto(self):
        await self.advanced()
        code=(await self.manage("auto @buyer Hello")).split()[-1]
        await self.manage("confirm "+code)
        g=await self.p.grant(1,self.b)
        await g.call("draft_message",dict(target="@buyer",text="Hello!"))
        self.b.send.assert_not_called()
        g=await self.p.grant(1,self.b)
        await g.call("draft_message",dict(target="@buyer",text="Hello"))
        self.b.send.assert_awaited_once_with(900,"Hello")
        g=await self.p.grant(1,self.b)
        with self.assertRaises(ZAMError):
            await g.call("draft_message",dict(target="@buyer",text="Hello"))

    async def test_integration(self):
        def request(fn,**args):
            return {"choices":[{"message":{"tool_calls":[{"id":fn,"function":{"name":fn,"arguments":json.dumps(args)}}]}}]}
        self.api.complete.side_effect=[request("read_chat",target="@buyer"),
            request("draft_message",target="@buyer",text="Hello"),
            {"choices":[{"message":{"content":"Ready"}}]}]
        g=await self.p.grant(1,self.b,"@buyer",5)
        with self.assertRaises(ZAMError):
            await self.a.run((1,2,0),"ask","test",source={"level":"standard"},grant=g)
        response=await self.a.run((1,1,0),"ask","test",source={"level":"standard"},grant=g)
        text=response["messages"][0]["content"]
        self.assertIn(".zam confirm",text)
        self.assertNotIn(text.split()[-1],str(self.api.complete.await_args_list))
        self.b.send.assert_not_called()
        self.assertFalse(self.a.memory.recent("[1, 1, 0]","main",0))
