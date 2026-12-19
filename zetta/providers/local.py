import os
import asyncio
import aiohttp


class ZAMError(Exception):
    pass


class LocalProvider:
    def __init__(self, port=None, key=None):
        port=int(port or os.getenv("ZAM_LOCAL_PORT","18763"))
        self.url = f"http://127.0.0.1:{port}/v1"
        self.key = key or os.getenv("ZAM_LOCAL_KEY")

    async def request(self, path, body=None, task="chat"):
        if not self.key:
            raise ZAMError("🚫 Локальный API недоступен. Запусти Heroku + ZAM через ярлык.")
        headers = {"Authorization": "Bearer " + self.key, "X-ZAM-Task": task}
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8),trust_env=False) as http:
            async with http.request("GET" if body is None else "POST",self.url+path,
                                    json=body,headers=headers,allow_redirects=False) as response:
                if response.status != 200:
                    raise ZAMError(f"⚠️ Ошибка API (HTTP {response.status}).")
                return await response.json()

    async def complete(self, body, task="chat"):
        return await self.request("/chat/completions",body,task)

    async def models(self):
        return [m["id"] for m in (await self.request("/models"))["data"]]
