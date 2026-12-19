"""Local interactive demo without Telegram."""
import asyncio

from zetta.core import Agent, ZAMError
from zetta.providers.local import LocalProvider


async def main():
    import sys
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tests"))
    import test_server
    runner = await test_server.start()
    agent = Agent(LocalProvider())
    commands = {".zam": "status", ".zai": "ask", ".zmodel": "model", ".zclear": "clear"}
    print("🟣 ZAM · Локальная демонстрация. Команды .zam, выход .exit")
    while True:
        try:
            line = (await asyncio.to_thread(input,"> ")).strip()
        except EOFError:
            break
        if not line:
            continue
        if line == ".exit":
            break
        command, _, text = line.partition(" ")
        if not line.startswith("."):
            command, text = ".zai", line
        try:
            plan = await agent.run("console", commands.get(command), text.strip())
            for item in plan["messages"]:
                print(item["content"])
        except ZAMError as exc:
            print(exc)


    agent.close()
    await runner.cleanup()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
