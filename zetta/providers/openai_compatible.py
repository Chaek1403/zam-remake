"""SSE adapters. No redirects, provider fallback or automatic retries."""
import asyncio
import json
import aiohttp
from zetta.providers.catalog import provider_credentials
from zetta.providers.anthropic import anthropic_body
from zetta.providers.local import ZAMError


async def sse_message(lines,claude,progress):
    text=""
    call_id=name=args=""
    complete=False
    total=0
    async for line in lines:
        total+=len(line)
        if total>8_000_000:
            raise ValueError
        if not line.startswith(b"data:"):
            continue
        raw=line[5:].strip()
        if raw==b"[DONE]" and not claude:
            complete=True
            break
        event=json.loads(raw)
        if event.get("error") or event.get("type")=="error":
            raise ValueError
        piece=""
        if claude:
            kind=event["type"]
            delta=event.get("delta",{})
            if kind=="message_stop":
                complete=True
                break
            if kind=="message_delta" and delta.get("stop_reason") in ("max_tokens","refusal"):
                raise ValueError
            if kind=="content_block_start":
                block=event["content_block"]
                if block["type"]=="tool_use":
                    if call_id:
                        raise ValueError
                    call_id,name=block["id"],block["name"]
            if delta.get("type")=="text_delta":
                piece=delta["text"]
            if delta.get("type")=="input_json_delta":
                args+=delta["partial_json"]
        else:
            if not event.get("choices"):
                continue
            choice=event["choices"][0]
            if choice.get("finish_reason") in ("length","content_filter","error"):
                raise ValueError
            delta=choice.get("delta") or {}
            piece=delta.get("content") or ""
            for part in delta.get("tool_calls") or []:
                if part.get("index",0)!=0:
                    raise ValueError
                call_id+=part.get("id") or ""
                fn=part.get("function") or {}
                name+=fn.get("name") or ""
                args+=fn.get("arguments") or ""
        text+=piece
        if len(text)>8000 or len(args)>64000:
            raise ZAMError("Ответ слишком длинный. Попроси модель сократить его.")
        if piece and progress and not call_id:
            await progress(text)
    if not complete or not (text.strip() or call_id):
        raise ValueError
    msg={"role":"assistant","content":text}
    if call_id:
        msg["tool_calls"]=[{"id":call_id,"type":"function","function":{"name":name,"arguments":args}}]
    return {"choices":[{"message":msg}]}


class CloudProvider:
    def __init__(self,route,progress=None):
        self.vendor,_,self.model=route.partition(":")
        self.progress=progress

    async def complete(self,body,task="chat"):
        endpoint,key=provider_credentials(self.vendor)
        claude=self.vendor=="anthropic"
        data={"messages":body["messages"],"model":self.model,"stream":True}
        if body.get("tools"):
            data["tools"]=body["tools"]
        if claude:
            data=anthropic_body(data)
            headers={"x-api-key":key,"anthropic-version":"2023-06-01"}
        else:
            headers={"Authorization":"Bearer "+key}
            if self.vendor=="deepseek":
                data["thinking"]={"type":"disabled"}
        try:
            timeout=aiohttp.ClientTimeout(total=180,sock_read=75)
            async with aiohttp.ClientSession(timeout=timeout,trust_env=False) as client:
                async with client.post(endpoint,json=data,headers=headers,allow_redirects=False) as reply:
                    if reply.status!=200:
                        raise ZAMError(f"⚠️ {self.vendor} · HTTP {reply.status}. Повтора не было.")
                    return await sse_message(reply.content,claude,self.progress)
        except (aiohttp.ClientError,OSError,asyncio.TimeoutError,ValueError,TypeError,AttributeError,KeyError,IndexError):
            raise ZAMError(f"⚠️ {self.vendor} · поток прерван или неверный ответ. Повтора не было.") from None
