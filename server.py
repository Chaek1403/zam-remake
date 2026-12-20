"""Loopback Chat Completions service. Offline demo unless explicitly enabled."""
import json
import os
import socket
import sys
import time
import uuid
import secrets
from aiohttp import web

MODELS = ("demo-chat", "demo-fast", "demo-code")
PORT = 18763


def create_app(key, gateway=None):
    from zam_gateway import MODEL, GatewayError
    catalog = (MODEL,) if gateway else MODELS
    @web.middleware
    async def auth(request, handler):
        if not secrets.compare_digest(request.headers.get("Authorization","").encode(),
                                      ("Bearer " + key).encode()):
            return web.json_response({"error":{"message":"Unauthorized"}}, status=401)
        return await handler(request)

    app = web.Application(middlewares=[auth], client_max_size=1024*1024)

    async def models(request):
        return web.json_response({"object":"list","data":[
            {"id":m,"object":"model","owned_by":"zam-local"} for m in catalog]})

    async def complete(request):
        try:
            body = await request.json()
            model, msgs = body["model"], body["messages"]
            if model not in catalog or not isinstance(msgs,list) or not msgs or body.get("stream"):
                raise ValueError
            if any(m["role"] not in ("system","assistant","user","tool") or
                   not isinstance(m["content"],str) for m in msgs) or msgs[-1]["role"] not in ("user","tool"):
                raise ValueError
        except (ValueError, TypeError, KeyError):
            return web.json_response({"error":{"message":"Invalid request"}},status=400)
        count = sum(m["role"]=="user" for m in msgs)
        ident = uuid.uuid4().hex[:10]
        text = f"Тестовый ответ №{count}. Модель не подключена."
        message={"role":"assistant","content":text}
        if gateway:
            if request.headers.get("X-ZAM-Preview")=="1":
                stream=web.StreamResponse(headers={"Content-Type":"application/x-ndjson"})
                await stream.prepare(request)
                async def write(event):
                    await stream.write((json.dumps(event)+"\n").encode())
                async def preview(value):
                    await write({"preview":value})
                try:
                    final=await gateway.complete(body,preview)
                    await write({"message":final})
                except GatewayError as exc:
                    await write({"error":exc.code})
                return stream
            try:
                message=await gateway.complete(body)
            except GatewayError as exc:
                return web.json_response({"error":{"message":"Antigravity request failed"}},status=exc.code)
        elif body.get("tools"):
            last=max(i for i,m in enumerate(msgs) if m["role"]=="user")
            meta=json.loads(msgs[last-1]["content"].split("\n")[-1])
            results=[json.loads(m["content"]) for m in msgs[last+1:] if m["role"]=="tool"]
            pending=[f["id"] for f in meta["files"] if not any(r.get("id")==f["id"] for r in results)]
            fn=None
            if meta["skill"] and not any("instruction" in r for r in results):
                fn,args="load_skill",{"name":meta["skill"]}
            elif pending:
                fn,args="read_document",{"id":pending[0],"offset":0}
            elif meta["export"] and not any("created" in r for r in results):
                source=msgs[last]["content"]
                if source.startswith("{"):
                    try:
                        obj=json.loads(source)
                        source=obj.get("instruction") or obj.get("quoted_text") or source
                    except (ValueError,AttributeError):
                        pass
                chunks=[s.strip() for s in source.split("|") if s.strip()] or [source]
                fn,args="render_document",{"format":meta["export"],"sections":[
                    {"title":f"ZAM · {i}","body":s} for i,s in enumerate(chunks,1)]}
            if fn:
                message={"role":"assistant","content":"","tool_calls":[{"id":"call_"+ident,"type":"function",
                         "function":{"name":fn,"arguments":json.dumps(args,ensure_ascii=False)}}]}
            else:
                if meta["files"]:
                    message["content"]+="\nФайлов проверено: "+str(len(meta["files"]))+" (первые 1600 символов каждого)."
                if meta["skill"]:
                    message["content"]+="\nНавык загружен — "+meta["skill"]
        return web.json_response({"id":"chatcmpl-"+ident,"object":"chat.completion",
            "created":int(time.time()),"model":model,"choices":[{"index":0,"finish_reason":"tool_calls" if "tool_calls" in message else "stop",
            "message":message}]})

    app.router.add_get("/v1/models",models)
    app.router.add_post("/v1/chat/completions",complete)
    return app


if __name__ == "__main__":
    gateway=None
    if os.getenv("ZAM_BACKEND")=="antigravity":
        from zam_gateway import Gateway
        gateway=Gateway(os.environ["ZAM_AGENT_DIR"])
    if len(sys.argv)==1:
        key=os.environ.get("ZAM_LOCAL_KEY")
        if not key:
            raise SystemExit("Set ZAM_LOCAL_KEY before starting the demo.")
        web.run_app(create_app(key,gateway),host="127.0.0.1",port=int(os.getenv("ZAM_LOCAL_PORT",PORT)),handler_cancellation=True,access_log=None)
        sys.exit(0)
    listener = socket.socket(fileno=int(sys.argv[1]))
    web.run_app(create_app(sys.stdin.readline().strip(),gateway),sock=listener,
                handler_cancellation=True,access_log=None,print=None,shutdown_timeout=2)
