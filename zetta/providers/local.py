import os
import asyncio
import json
import aiohttp


class ZAMError(Exception):
    pass


class LocalProvider:
    def __init__(self, port=None, key=None):
        port=int(port or os.getenv("ZAM_LOCAL_PORT","18763"))
        self.live = os.getenv("ZAM_BACKEND")=="antigravity"
        self.url = f"http://127.0.0.1:{port}/v1"
        self.key = key or os.getenv("ZAM_LOCAL_KEY")

    async def request(self, path, body=None, task="chat", preview=None):
        if not self.key:
            raise ZAMError("🚫 Локальный API недоступен. Запусти Heroku + ZAM через ярлык.")
        headers = {"Authorization": "Bearer " + self.key, "X-ZAM-Task": task}
        if preview:
            headers["X-ZAM-Preview"]="1"
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=165 if self.live and body else 8),trust_env=False) as http:
            async with http.request("GET" if body is None else "POST",self.url+path,
                                    json=body,headers=headers,allow_redirects=False) as response:
                status=response.status
                if preview and status==200 and response.content_type=="application/x-ndjson":
                    async for line in response.content:
                        event=json.loads(line)
                        if "error" in event:
                            status=event["error"]
                            break
                        if "message" in event:
                            return {"choices":[{"message":event["message"]}]}
                        await preview(event["preview"])
                    else:
                        raise ZAMError("Ответ Antigravity прерван.")
                if status != 200:
                    if self.live and status in (409,502,503,504):
                        raise ZAMError({409:"Gemini ещё обрабатывает запрос. Попробуй чуть позже.",
                                        502:"Gemini не вернул корректный ответ. Проверь сессию Antigravity.",
                                        503:"Antigravity недоступен. Проверь приложение и вход в аккаунт.",
                                        504:"Gemini не ответил за 150 секунд. Запрос не повторялся."}[status])
                    raise ZAMError(f"⚠️ Ошибка API (HTTP {status}).")
                return await response.json()

    async def complete(self, body, task="chat"):
        return await self.request("/chat/completions",body,task)

    async def models(self):
        return [m["id"] for m in (await self.request("/models"))["data"]]
