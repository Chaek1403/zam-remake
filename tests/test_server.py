import asyncio
import os
import sys
from pathlib import Path
from aiohttp import web
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from server import create_app


async def start():
    os.environ["ZAM_LOCAL_KEY"]="offline-test-only"
    runner=web.AppRunner(create_app(os.environ["ZAM_LOCAL_KEY"]),access_log=None)
    await runner.setup()
    site=web.TCPSite(runner,"127.0.0.1",0)
    await site.start()
    os.environ["ZAM_LOCAL_PORT"]=str(runner.addresses[0][1])
    return runner
