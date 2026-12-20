import base64
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock,patch

from zetta.core import Agent
from zetta.providers.local import ZAMError
from zetta.tools.agent_files import AgentFiles


def response(name=None,**args):
    msg={"content":"ok"}
    if name:
        msg={"content":"","tool_calls":[{"id":"call","type":"function","function":{
             "name":name,"arguments":json.dumps(args)}}]}
    return {"choices":[{"message":msg}]}


class AgentFilesTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)
        env=patch.dict(os.environ,ZAM_AGENT_FILES=str(self.path/"private"))
        env.start()
        self.addCleanup(env.stop)
        self.api=AsyncMock()
        self.api.live=True
        self.agent=Agent(self.api,self.path/"state.db")
        self.addCleanup(self.agent.close)
        self.files=AgentFiles(self.agent.memory.workspace,"1",[])

    async def test_remember_no_history(self):
        self.api.complete.return_value=response()
        await self.agent.run(1,"role","demo private-role")
        await self.agent.run(1,"ask","private-chat")
        session=self.api.complete.await_args.args[0]["user"]
        for note in ("mint","tea"):
            self.api.complete.return_value=response("save_profile",profile="mint "+note)
            await self.agent.run(1,"remember",note,source={"chat_title":"never-send"})
            payload=self.api.complete.await_args.args[0]
            self.assertNotEqual(session,payload["user"])
            self.assertTrue(payload["zam_ephemeral"])
            self.assertEqual([t["function"]["name"] for t in payload["tools"]],["save_profile"])
            for forbidden in ("private-role","private-chat","never-send"):
                self.assertNotIn(forbidden,str(payload))
        self.assertIn("mint mint",str(payload))
        self.assertEqual(len(self.agent.memory.recent("1","main",0)),1)
        self.assertIn("mint tea",str(await self.agent.run(1,"memory")))
        self.assertNotIn("mint tea",str(await self.agent.run(2,"memory")))
        self.api.complete.return_value=response()
        await self.agent.run(1,"ask","hello")
        payload=self.api.complete.await_args.args[0]
        self.assertEqual(payload["user"],session)
        self.assertNotIn("mint",str(payload))
        await self.agent.run(1,"forget","profile")
        self.assertNotIn("mint",str(await self.agent.run(1,"memory")))

    async def test_main_cloud_and_fail_closed(self):
        self.agent.catalog.add("openai:test")
        await self.agent.run(1,"model","1")
        with patch("zetta.core.agent.CloudProvider") as factory:
            client=AsyncMock()
            factory.return_value=client
            client.complete.return_value=response("save_profile",profile="saved")
            await self.agent.run(1,"remember","note")
            factory.assert_called_with("openai:test")
            self.assertNotIn("user",client.complete.await_args.args[0])
            for bad in (response(),response("save_profile",profile="a"*1201),response("workspace_delete",path="files/x")):
                client.complete.return_value=bad
                with self.assertRaises(ZAMError):
                    await self.agent.run(1,"remember","bad")
                self.assertIn("saved",str(await self.agent.run(1,"memory")))
        self.api.complete.assert_not_awaited()

    async def test_tool_round_trip(self):
        path="skills/mini/SKILL.md"
        self.api.complete.side_effect=[
            response("workspace_write",path=path,content="---\nname: mini\ndescription: check\n---\nsecret body",version="new",encoding="utf8"),
            response(),response("workspace_read",path=path,offset=0),response(),response()]
        await self.agent.run(1,"ask","make skill")
        await self.agent.run(1,"ask","use it")
        packets=[c.args[0] for c in self.api.complete.await_args_list]
        self.assertIn("mini",str(packets[2]))
        self.assertNotIn("secret body",str(packets[2]))
        self.assertIn("secret body",str(packets[3]))
        await self.agent.run(1,"ask","--once hello")
        self.assertNotIn("tools",self.api.complete.await_args.args[0])

    def test_file_safety(self):
        f=self.files
        outside=self.path/"outside"
        outside.write_text("unchanged")
        (f.root/"files").mkdir()
        (f.root/"files"/"link").symlink_to(self.path)
        os.link(outside,f.root/"files"/"alias")
        for path in ("files/link/outside","files/alias","files/../outside","/tmp/x","SIMULATION.md","files/.env"):
            self.assertIn("error",f.call("workspace_read",dict(path=path,offset=0)))
            self.assertIn("error",f.call("workspace_write",dict(path=path,version="new",encoding="utf8",content="x")))
        self.assertEqual(outside.read_text(),"unchanged")

    def test_versions(self):
        f=self.files
        path="files/docs/test.bin"
        args=dict(path=path,version="new",encoding="base64",content=base64.b64encode(b'\xff').decode())
        self.assertEqual(f.call("workspace_write",args)["status"],"created")
        self.assertIn("error",f.call("workspace_write",args))
        result=f.call("workspace_read",dict(path=path,offset=0))
        self.assertEqual(result["content"],args["content"])
        deletion=dict(path=path,version=result["version"])
        (f.root/path).write_text("change")
        self.assertIn("error",f.call("workspace_delete",deletion))
        deletion["version"]=f.call("workspace_read",dict(path=path,offset=0))["version"]
        self.assertEqual(f.call("workspace_delete",deletion)["status"],"deleted")
        self.assertFalse((f.root/path).exists())
