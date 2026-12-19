from zetta.core.router import route_for
from zetta.tools import tool_rounds
from zetta.skills import Skills
from zetta.storage.workspace import write_private
import aiohttp
import asyncio
import json
import re
from weakref import WeakValueDictionary
from zetta.memory import Memory, tokens, cost
from zetta.core.context import context
from zetta.providers.local import ZAMError


HELP = """🟣 Zetta AI Models
Модель: {model}
Роль: {role}
Диалог: {name}

.zai <запрос>
.help ZAM — список команд

Демо-режим. Реальные модели не подключены."""


def name_ok(value):
    if not re.fullmatch(r"[\w-]{1,32}", value) or value in ("off","del"):
        raise ZAMError("🤔 Укажи название без пробелов, до 32 символов.")


def plan(text):
    return {"delivery":"edit","messages":[{"type":"text","content":text}]}


class Agent:
    def __init__(self, provider, path=":memory:"):
        self.provider = provider
        self.memory = Memory(path)
        self.locks = WeakValueDictionary()

    def close(self):
        self.memory.db.close()
        if self.memory.workspace.temp:
            self.memory.workspace.temp.cleanup()

    async def run(self, scope, action, text="", quote="", paths=()):
        scope=json.dumps(scope)
        lock=self.locks.setdefault(scope,asyncio.Lock())
        async with lock:
            try:
                return await self._process(scope, action, text.strip(), quote, paths)
            except ZAMError:
                raise
            except (OSError, asyncio.TimeoutError, aiohttp.ClientError):
                raise ZAMError("⚠️ Локальный API не отвечает. Попробуй ещё раз.") from None

    async def _process(self, scope, action, text, quote, paths):
        p=self.memory.load(scope)
        name=p["current"]
        ses=p["sessions"][name]
        roles=p["roles"]
        routes=p["routes"]
        facts=p["facts"]
        first,_,rest=text.partition(" ")
        rest=rest.strip()
        pair=None
        result=""
        workspace=self.memory.workspace
        workspace.sweep()
        skills=Skills(workspace.folder(scope,"skills"))
        selected=fmt=""
        artifact=None
        if action=="skill":
            return plan(await skills.manage(text,quote))
        if action=="export":
            if first not in ("pdf","docx","pptx") or not (rest or quote):
                raise ZAMError(".zexport pdf текст · docx · pptx")
            selected=fmt=first
            text=rest
            action="ask"
        elif action in ("ask","code") and first.startswith("@") and first[1:] in skills.catalog():
            selected=first[1:]
            text=rest
        if paths and not text:
            text="Прочитай вложения."
        if action=="status":
            return plan(HELP.format(model=routes["chat"],role=ses["role"] or "не задана",name=name))
        if action in ("ask","code","translate","rewrite"):
            task,model=route_for(routes,action)
            if task in ("translate","rewrite"):
                if not quote:
                    raise ZAMError("🤔 Ответь на сообщение, которое нужно " + ("перевести." if task=="translate" else "переписать."))
                if task=="translate":
                    prompt="Переведи на указанный язык. Верни только перевод."
                    instruction=text or "русский"
                else:
                    prompt="Перепиши текст по инструкции. Верни только черновик."
                    presets={"короче":"Сократи, сохрани смысл","мягче":"Смягчи тон",
                             "деловой":"Используй деловой стиль","исправь":"Исправь ошибки"}
                    instruction=presets.get(text,text or "Исправь ошибки и улучши ясность")
                messages=[{"role":"system","content":prompt},
                          {"role":"user","content":json.dumps({"instruction":instruction,"source":quote},ensure_ascii=False)}]
                if cost(messages)>p["limit"]-512:
                    raise ZAMError("Текст не помещается. Попробуй разделить его на части.")
            else:
                if not text and not quote:
                    raise ZAMError("🤔 Введи запрос или ответь на сообщение.")
                content=json.dumps({"instruction":text,"quoted_text":quote},ensure_ascii=False) if quote else text
                rows=self.memory.recent(scope,name,ses["last"])
                messages,_=context(p,ses,rows,content)
                if task=="code":
                    messages.insert(0,{"role":"system","content":"Помоги с программированием."})
                    if cost(messages)>p["limit"]-512:
                        raise ZAMError("⚠️ Превышен лимит контекста. Сократи запрос.")
            response,artifact,used,generated=await tool_rounds(self.provider,model,messages,task,p["limit"],
                paths,skills,selected,fmt,workspace.scratch)
            try:
                result=response["choices"][0]["message"]["content"]
                if not isinstance(result,str) or not result.strip() or len(result)>8000:
                    raise ValueError
            except (KeyError,TypeError,IndexError,ValueError):
                raise ZAMError("⚠️ Ошибка при обработке ответа модели.") from None
            if task in ("chat","code"):
                pair=(content,result)
            # Keep the displayed request separate from prompt history and usage.
            query = " ".join(text.split())[:240]
            header = f"💡 Ответ модели {model}:"
            shown = (f"❔ Запрос:\n{query}\n\n" if query else "") + header + "\n" + result
            usage=p["usage"].setdefault(model,[0,0,0])
            usage[0]+=1
            usage[1]+=used
            usage[2]+=tokens(result)+generated
            result=shown
        elif action in ("model","route"):
            models=await self.provider.models()
            if text:
                key,value=("chat",text) if action=="model" else (first,rest)
                if key not in routes or value not in models:
                    raise ZAMError("🚫 Неверная модель или задача. Проверь .zmodel и .zroute.")
                routes[key]=value
                result=f"✅ Модель изменена на {value}." if action=="model" else f"✅ Модель для {key} изменена на {value}."
            elif action=="model":
                result="📝 Доступные модели:\n"+"\n".join(models)+f"\n\nТекущая модель: {routes['chat']}\n.zmodel <название>"
            else:
                result="⚙️ Модели по задачам:\n"+"\n".join(f"{k} — {v}" for k,v in routes.items())+"\n\n.zroute rewrite demo-fast"
        elif action=="role":
            if not text:
                result=("🎭 Роль: "+(ses["role"] or "не задана")+"\n"+("Доступные роли: "+", ".join(roles) if roles else "Список ролей пуст.")+
                        "\n\n.zrole <название> <инструкция>\n.zrole off — отключить роль\n.zrole del <название> — удалить\n\nМожно ответить на файл .md командой .zrole <название>.")
            elif text=="off":
                ses["role"]=""
                result="🎭 Роль отключена."
            elif first=="del":
                if rest not in roles:
                    raise ZAMError("🚫 Роль не найдена.")
                (workspace.folder(scope,"roles")/(rest+".md")).unlink()
                del roles[rest]
                for s in p["sessions"].values():
                    if s["role"]==rest:
                        s["role"]=""
                result="✅ Роль удалена."
            else:
                name_ok(first)
                prompt=rest or quote
                if prompt:
                    if len(prompt.encode())>32768 or tokens(prompt)>2048 or (len(roles)>=40 and first not in roles):
                        raise ZAMError("⚠️ Максимум 40 ролей по 2048 токенов.")
                    write_private(workspace.folder(scope,"roles")/(first+".md"),prompt)
                    roles[first]=prompt
                if first not in roles:
                    raise ZAMError("🤔 Укажи инструкцию после названия роли.")
                ses["role"]=first
                result=f"🎭 Роль ИИ установлена: {first}"
        elif action in ("new","use","sessions"):
            if action=="sessions":
                result="💬 Доступные диалоги:\n"+", ".join(p["sessions"])+f"\nТекущий диалог: {name}\n.zuse имя"
            else:
                name_ok(text)
                if action=="new":
                    if text in p["sessions"] or len(p["sessions"])>=40:
                        raise ZAMError("⚠️ Название занято или достигнут лимит в 40 диалогов.")
                    p["sessions"][text]={"last":0,"summary":"","role":""}
                if text not in p["sessions"]:
                    raise ZAMError("🚫 Диалог не найден. Создать новый — .znew <название>")
                p["current"]=text
                result=f"💬 Выбран диалог: {text}"
        elif action=="remember":
            if not text or tokens(text)>120 or len(facts)>=20:
                raise ZAMError("🤔 Укажи факт после .zremember. Лимит — 20 фактов по 120 токенов.")
            facts.append(text)
            result=f"✅ Факт №{len(facts)} сохранён."
        elif action=="forget":
            if not text.isdecimal() or len(text)>2 or not 1<=int(text)<=len(facts):
                raise ZAMError("Укажи номер факта из .zmemory")
            facts.pop(int(text)-1)
            result="✅ Факт удалён из закреплённых."
        elif action=="memory":
            result="📝 Закреплённые факты:\n"+("\n".join(f"{i}. {v}" for i,v in enumerate(facts,1)) or "Список пуст. Добавить — .zremember <текст>")
        elif action=="find":
            if not text:
                raise ZAMError("🤔 Укажи текст для поиска.")
            result="🔎 "+("\n".join(self.memory.search(scope,name,text)) or "В этом диалоге ничего не найдено.")
        elif action=="clear":
            if text and name!=text:
                raise ZAMError("⚠️ Диалог изменился. Открой меню заново.")
            if not ses["last"] and not self.memory.recent(scope,name,0):
                return plan("📭 История диалога пуста.")
            ses.update(last=0,summary="")
            result="🗑️ История диалога очищена."
        elif action in ("context","compact"):
            if text and action=="context":
                if not text.isdecimal() or len(text)>7 or not 2048<=int(text)<=1000000:
                    raise ZAMError("🤔 Укажи лимит от 2048 до 1 000 000 токенов.")
                p["limit"]=int(text)
            rows=self.memory.recent(scope,name,ses["last"])
            msgs,n=context(p,ses,rows,force=action=="compact")
            if action=="compact":
                result=f"✅ История сжата. Обработано пар: {n}." if n else "📭 Нет сообщений для сжатия."
            else:
                result=(f"💬 Контекст диалога {name}\nТокенов: ≈{cost(msgs)} из {p['limit']} (o200k_base)\nРезерв для ответа: 512\nСводка: {tokens(ses['summary'])}")
        elif action=="stats":
            result="📊 Статистика запросов\n"+("\n".join(f"{m} — {u[0]} (вход ≈{u[1]}, выход {u[2]})" for m,u in p["usage"].items()) or "Запросов пока нет.")
        else:
            raise ZAMError("🤔 Неизвестная команда. Список команд — .help ZAM")
        self.memory.save(scope,p,pair,action=="clear")
        response=plan(result)
        if artifact:
            response["messages"].append({"type":"file","name":"ZAM."+artifact[0],"data":artifact[1]})
        return response
