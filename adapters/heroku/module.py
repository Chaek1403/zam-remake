from zetta.core.access import LEVELS
from zetta.providers.catalog import ENDPOINTS, validate_route, rate_notice
import time
import secrets
from zetta.core.permissions import same_album, owner_command
from .. import loader, utils
import tempfile
import re
import json
import os
import asyncio
from pathlib import Path
from zetta.core import Agent, plan
from zetta.providers.local import LocalProvider, ZAMError
from zetta.core.delivery import deliver, render_html, split_text

__version__ = (1,0,0)


class TelegramAccess:
    def __init__(self,client,owner):
        self.client,self.owner=client,owner

    async def resolve(self,alias,*,human=False):
        try:
            entity=await self.client.get_entity(alias)
        except Exception:
            raise ZAMError("Не удалось найти адресата.") from None
        if (type(entity).__name__!="User" or entity.id in (self.owner,777000,42777)
                or getattr(entity,"deleted",False) or alias in ("@botfather","@telegram")
                or (getattr(entity,"username",None) or "").lower()!=alias[1:]):
            raise ZAMError("Доступны только личные диалоги и боты с публичным именем.")
        if human and (getattr(entity,"bot",False) or getattr(entity,"support",False)):
            raise ZAMError("Для доступа друга выбери человека.")
        return entity.id

    async def read(self,peer,limit):
        rows=await self.client.get_messages(peer,limit=limit)
        return [{"author":"owner" if row.out else "peer","text":row.raw_text[:400]}
                for row in reversed(rows) if row.raw_text]

    async def send(self,peer,text):
        await self.client.send_message(peer,text,parse_mode=None,link_preview=False)


@loader.tds
class ZAMMod(loader.Module):
    """Zetta AI Models | Управление моделями и диалогами."""
    strings = {"name":"ZAM"}

    async def client_ready(self):
        folder=Path(os.getenv("ZAM_STATE_DIR",str(Path.home()/".local/state/zam")))
        folder.mkdir(mode=0o700,parents=True,exist_ok=True)
        file=folder/f"zam-{self.tg_id}.sqlite3"
        file.touch(mode=0o600,exist_ok=True)
        self.agent=Agent(LocalProvider(),file)
        self.running={}
        self.tickets={}
        self._clock=time.monotonic

    async def on_unload(self):
        tasks=list(self.running.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        self.tickets.clear()
        self.agent.close()
        self.agent=None

    async def _menu(self,scope,action="status",value="",page=0):
        def btn(title,cmd,arg="",style=None,index=0):
            button={"text":title,"callback":self._click,"args":(scope,cmd,arg,index),"force_me":True}
            if style:
                button["style"]=style
            return button

        home=[[btn("Модели","model",style="primary"),btn("Роли","role")],
              [btn("Диалоги","sessions"),btn("Контекст","context")],
              [btn("Задачи","route"),btn("Статистика","stats")],
              [btn("Память","facts"),btn("Команды","commands")]]
        home.append([btn("Провайдеры","vendors")])
        home[-1].append(btn("База знаний","kb"))
        if scope[0]==scope[1]:
            home.append([btn("🔐 Допуск","access"),btn("Контакты","friend")])
        choices=[]
        if action=="vendors":
            text="Провайдеры · Добавить модель\nВыбери API и введи только название модели. Ключи вводятся на компьютере."
            rows=[[btn(v,"vendor",v) for v in list(ENDPOINTS)[i:i+2]] for i in range(0,len(ENDPOINTS),2)]
        elif action=="vendor" and value in ENDPOINTS:
            text=f"{value} · Введи ID модели, без ключа.\nТекстовый режим: .zam add {value} имя"
            rows=[[{"text":"Добавить собственную модель","input":"Проверить название модели",
                    "handler":self._model_input,"args":(scope,value),"force_me":True}]]
        elif action=="preview":
            validate_route(value)
            text="Сохранить "+value+"?\n"+rate_notice(value)+"\nВыбранная модель получит контекст, если не указать --once."
            rows=[[btn("Сохранить","save_model",value,"success"),btn("Отмена","vendors")]]
        elif action=="save_model":
            index=self.agent.catalog.add(value)
            text=f"✅ Модель №{index} · {value}\n.zai --model {index} запрос"
            rows=[[btn("Назначить","route")]]
        elif action=="friend" and scope[:2]==(self.tg_id,self.tg_id):
            text=self.agent.access.contacts(self.tg_id)
            rows=[]
        elif action=="access" and scope[0]==scope[1]:
            text=await self.agent.access.manage(self.tg_id,"access "+value,TelegramAccess(self._client,self.tg_id))
            rows=[[btn(label,"access",key)] for key,label in LEVELS.items()]
        elif action=="route_for":
            text=f"📝 Выбери модель для {value}:"
            choices=[btn(m,"route",value+" "+m) for m in await self.agent.choices()]
            rows=[]
        elif action=="ask_clear":
            name=self.agent.memory.load(json.dumps(scope))["current"]
            text=f"🤔 Очистить историю диалога {name}?\nРоль и закреплённые факты сохранятся."
            rows=[[btn("Очистить","clear",name,"danger"),btn("Отмена","status")]]
        elif action=="facts":
            text="📝 Память чата\n.zai Покажи мой long-memory\n.zai Запомни в long-memory, что …\n.zremember <факт> — основной моделью вне диалога\n.zforget profile — удалить профиль\n.zforget <номер> — удалить закреплённый факт\n.zmemory — показать профиль и факты в чате\n.zfind <текст> — поиск по истории"
            rows=[]
        elif action=="commands":
            text=("💬 Команды Zetta AI Models\n.zai <запрос>\n.zcode <задача>\n"
                  ".rewrite <инструкция>\n.translate <язык>\n.zskill · .zexport pdf|docx|pptx текст\n.zai по reply на документ или альбом\n.zai --web запрос · .zam kb\n.zai Прочитай https://example.com/\n.zai Установи навык <ссылка GitHub на SKILL.md>\n.zam friend — контакты в Избранном\n\nДля перевода и правки ответь на сообщение.\n.help ZAM — все команды")
            rows=[]
        else:
            if action=="clear" and not value:
                raise ZAMError("⚠️ Диалог изменился. Открой меню заново.")
            response=await self.agent.run(scope,action,value)
            text=response["messages"][0]["content"]
            data=self.agent.memory.load(json.dumps(scope))
            rows=[]
            if action=="status":
                return render_html(text),home
            if action=="model" and not value:
                choices=[btn(m,"model",m) for m in await self.agent.choices()]
            elif action=="route" and not value:
                rows=[[btn("Чат","route_for","chat"),btn("Код","route_for","code")],
                      [btn("Перевод","route_for","translate"),btn("Правка","route_for","rewrite")]]
            elif action=="role" and not value:
                choices=[btn(r,"role",r) for r in data["roles"]]+[btn("Отключить","role","off")]
            elif action=="sessions":
                choices=[btn(n,"use",n) for n in data["sessions"]]
                rows=[[btn("Очистить историю","ask_clear")]]
            elif action=="context":
                rows=[[btn("Сжать историю","compact")]]
                text+="\n.zcontext <лимит>"
        if choices:
            page=max(0,min(page,(len(choices)-1)//8))
            batch=choices[page*8:page*8+8]
            rows=[batch[i:i+2] for i in range(0,len(batch),2)]+rows
            pages=[]
            if page:
                pages.append(btn("←",action,value,index=page-1))
            if (page+1)*8<len(choices):
                pages.append(btn("→",action,value,index=page+1))
            if pages:
                rows.append(pages)
        rows.append([btn("⬅️ Назад","status")])
        return render_html(text),rows

    async def _model_input(self,call,value,scope,vendor):
        if call.from_user.id!=self.tg_id or scope[0]!=self.tg_id:
            return
        try:
            text,buttons=await self._menu(scope,"preview",vendor+":"+value.strip())
        except ZAMError:
            text,buttons=await self._menu(scope,"vendor",vendor)
            text="⚠️ Проверь ID модели.\n"+text
        await call.edit(text,reply_markup=buttons,force_me=True)

    async def _click(self,call,scope,action,value,page):
        if call.from_user.id!=self.tg_id or scope[0]!=self.tg_id:
            return
        try:
            text,buttons=await self._menu(scope,action,value,page)
            await call.edit(text,reply_markup=buttons,force_me=True)
            await call.answer()
        except ZAMError as exc:
            await call.answer(str(exc),show_alert=True)
        except Exception:
            await call.answer("⚠️ Не удалось обновить меню. Открой .zam ещё раз.")

    @loader.watcher("only_messages","in")
    async def watcher(self,message):
        if (not getattr(message,"is_private",False) or getattr(message,"out",True)
                or getattr(message,"via_bot_id",None) or getattr(message,"fwd_from",None)
                or getattr(message,"edit_date",None) or getattr(message,"media",None)):
            return
        peer=message.sender_id
        if not peer or peer==self.tg_id or peer!=message.chat_id:
            return
        line=getattr(message,"raw_text","") or ""
        key=("guest",peer)
        if not line.startswith(".zai ") or key in self.running or not self.agent:
            return
        question=line[5:].strip()
        if question.startswith("--") or not self.agent.access.guest(self.tg_id,peer):
            return
        self.running[key]=asyncio.current_task()
        try:
            answer=await self.agent.access.guest_answer(self.tg_id,peer,question,self.agent.provider)
            if answer:
                # One plain reply, always prefixed so generated commands cannot run.
                chunk=next(split_text(answer,3950))
                await message.reply("ZAM · "+chunk+("…" if chunk!=answer else ""),
                                    parse_mode=None,link_preview=False)
        except Exception:
            # Do not expose a guest question or private diagnostics in Heroku logs.
            return
        finally:
            self.running.pop(key,None)

    async def _handle(self,message,action):
        if (not owner_command(message.out,message.sender_id,self.tg_id)
                or getattr(message,"fwd_from",None) or getattr(message,"via_bot_id",None)) :
            return
        topic=utils.get_topic(message) or 0
        scope=(self.tg_id,message.chat_id,topic)
        if action=="stop":
            task=self.running.get(scope)
            stopped=bool(task and task.cancel())
            await deliver(message,plan("Останавливаю запрос в этой теме." if stopped else "Нет активного запроса."))
            return
        if action not in ("ask","code","rewrite","translate","export","remember"):
            return await self._execute(message,action,scope)
        if scope in self.running:
            await deliver(message,plan("Запрос уже выполняется. Для остановки введи .zstop"))
            return
        task=asyncio.create_task(self._execute(message,action,scope))
        self.running[scope]=task
        try:
            await task
        except asyncio.CancelledError:
            await deliver(message,plan("⏹ Обработка остановлена. Провайдер мог учесть запрос."))
        finally:
            self.running.pop(scope,None)

    async def _execute(self,message,action,scope):
        topic=scope[2]
        dispatched=False
        approved=None
        streamed=False
        initial=getattr(message,"raw_text","")
        last_update=self._clock()
        async def progress(partial):
            nonlocal last_update,streamed
            now=self._clock()
            if now-last_update>=5:
                last_update=now
                try:
                    await message.edit("💡 "+partial[-1750:]+" ▍",parse_mode=None,link_preview=False)
                    streamed=True
                except Exception:
                    last_update=float("inf")

        async def dispatch(response):
            nonlocal dispatched
            dispatched=True
            if streamed and initial and response["delivery"]!="edit":
                await message.edit(initial,parse_mode=None,link_preview=False)
            await deliver(message,response,topic=topic)

        # Use cached public-facing labels only. No lookup, phone, username or numeric ID.
        private = bool(getattr(message,"is_private",False))
        title = getattr(getattr(message,"chat",None),"title",None)
        source = {"sender":"owner","target":"current","topic":bool(topic),
                  "chat_type":"private" if private else "group" if getattr(message,"is_group",False) else "channel",
                  "delivery":["edit","reply","send"]}
        if not private and isinstance(title,str) and title.strip():
            source["chat_title"]=" ".join(title.split())[:100]
        text=(utils.get_args_raw(message) or "").strip()
        if action=="status" and text.partition(" ")[0]=="kb":
            action="kb"
            text=text.partition(" ")[2].strip()
        saved=message.chat_id==self.tg_id and not topic
        bridge=TelegramAccess(getattr(self,"_client",None),self.tg_id)
        policy=self.agent.access
        source["level"]=policy.get(self.tg_id)["level"]
        grant=None
        quote=""
        original=None
        try:
            if action=="status" and text.startswith("add "):
                parts=text.split()
                if len(parts)!=3:
                    raise ZAMError(".zam add провайдер имя_модели")
                route=parts[1]+":"+parts[2]
                index=self.agent.catalog.add(route)
                await deliver(message,plan(f"✅ Модель №{index} · {route}"))
                return
            if action=="ask":
                now=time.monotonic()
                self.tickets={k:v for k,v in self.tickets.items() if v[0]>now}
                if text.startswith("--confirm "):
                    ticket=self.tickets.pop(text.split(maxsplit=1)[-1],None)
                    if not ticket or ticket[1]!=scope:
                        raise ZAMError("Подтверждение недействительно или истекло.")
                    _,_,approved,text,original_message=ticket
                else:
                    original_message=message
                requested=re.match(r"^(?:--once\s+)?--model\s+(\S+)",text)
                if requested and not approved:
                    name=requested.group(1)
                    local=["gemini-helium-high"] if self.agent.provider.live else ["demo-chat","demo-code","demo-fast"]
                    route,saved_model=self.agent.catalog.resolve(name,local)
                    if not saved_model:
                        if len(self.tickets)>=16:
                            raise ZAMError("Слишком много ожиданий подтверждения.")
                        token=secrets.token_hex(6)
                        self.tickets[token]=(now+300,scope,route,text,message)
                        await deliver(message,plan("⚠️ Разовый запрос · "+route+"\n"+rate_notice(route)+
                            "\nПровайдер получит запрос, цитату, доступные вложения и контекст (без истории при --once). Модель не сохранится.\nПодтвердить за 5 минут: .zai --confirm "+token))
                        return
            else:
                original_message=message
            if action=="status" and text.partition(" ")[0] in ("friend","access","allow","auto","revoke","confirm","cancel"):
                if not saved:
                    raise ZAMError("Управляй допуском только в Избранном.")
                result=await policy.manage(self.tg_id,text,bridge)
                dispatched=True
                await deliver(message,plan(result))
                return
            if action=="ask":
                match=re.fullmatch(r"--to\s+(\S+)(?:\s+--read\s+(\d{1,2}))?\s+(.+)",text,re.S)
                if text.startswith("--to") and (not match or not saved or not self.agent.provider.live):
                    raise ZAMError("В Избранном с Gemini: .zai --to @username --read 5 запрос")
                if match:
                    alias,count,text=match.groups()
                    if text.startswith("--read") or not text.strip():
                        raise ZAMError("Укажи от 0 до 20 сообщений и запрос.")
                    grant=await policy.grant(self.tg_id,bridge,alias,int(count or 0))
                elif saved and self.agent.provider.live and "--once" not in text.split():
                    grant=await policy.grant(self.tg_id,bridge)
            if action=="status" and text!="text" and getattr(self.inline,"init_complete",False) is True:
                try:
                    title,keys=await self._menu(scope)
                    if await self.inline.form(text=title,message=message,reply_markup=keys,
                                              force_me=True,manual_security=True,ttl=900,silent=True):
                        return
                except Exception as exc:
                    print("ZAM menu:",type(exc).__name__,flush=True)
            if action in ("ask","code","translate","rewrite","role","skill","export","kb") and original_message.is_reply:
                original=await original_message.get_reply_message()
                sender=getattr(original,"sender",None)
                author="owner" if getattr(original,"sender_id",None)==self.tg_id else (
                    getattr(sender,"first_name",None) or getattr(sender,"title",None) or "participant")
                source["reply_to"]={"author":str(author)[:80],"kind":"document" if getattr(original,"document",None) else "message"}
                quote=getattr(original,"raw_text","") or ""
                if (action=="role" or (action=="skill" and text=="add")) and getattr(original,"file",None):
                    f=original.file
                    if not (f.name or "").lower().endswith(".md") or not f.size or f.size>32768:
                        raise ZAMError("Пришли файл .md до 32 КБ и ответь на него командой  .zrole имя или .zskill add")
                    try:
                        quote=(await original.download_media(bytes)).decode("utf-8-sig").strip()
                    except UnicodeError:
                        raise ZAMError("Сохрани файл в UTF-8 и попробуй ещё раз.")
            if action=="skill" and text=="add" and not getattr(original,"file",None):
                raise ZAMError("Ответь на SKILL.md командой .zskill add")
            if action=="clear":
                text=""
            with tempfile.TemporaryDirectory(dir=self.agent.memory.workspace.scratch,prefix="job-") as tmp:
                paths=[]
                if (action in ("ask","code") or (action=="kb" and text.startswith("add "))) and getattr(original,"document",None):
                    paths=await asyncio.wait_for(self._documents(original,Path(tmp)),90)
                response=await self.agent.run(scope,action,text,quote,paths,source=source,dispatch=dispatch,grant=grant,progress=progress,approved=approved)
        except ZAMError as exc:
            response=plan(str(exc))
        except Exception as exc:
            print("ZAM error:",type(exc).__name__,flush=True)
            response=plan("⚠️ Не удалось подтвердить операцию. Проверь результат перед повтором.")
        if not dispatched:
            if grant and grant.receipts:
                response["messages"][0]["content"]+="\n"+"\n".join(grant.receipts)
            await deliver(message,response,topic=topic)

    async def _documents(self, original, folder):
        items=[original]
        if original.grouped_id:
            ids=list(range(max(1,original.id-9),original.id+10))
            nearby=await self._client.get_messages(original.chat_id,ids=ids)
            items=sorted([m for m in nearby if same_album(original,m)
                         ],
                         key=lambda m:m.id)
        if not 1<=len(items)<=10 or not any(m.id==original.id for m in items):
            raise ZAMError("Не удалось собрать альбом.")
        paths=[]
        total=0
        for i,item in enumerate(items):
            f=item.file
            name=re.sub(r"[^\w. -]","_",getattr(f,"name","") or "")[-96:]
            total+=getattr(f,"size",0) or 0
            if Path(name).suffix.lower() not in (".doc",".docx",".pdf",".md",".txt"):
                raise ZAMError("Поддерживаются DOC, DOCX, PDF, MD и TXT.")
            if not f.size or f.size>10*1024**2 or total>25*1024**2:
                raise ZAMError("Лимит — 10 МБ на документ и 25 МБ на альбом.")
            path=folder/f"{i+1:02d}"
            path.mkdir(mode=0o700)
            path=path/name
            with path.open("xb") as target:
                await item.download_media(file=target)
            if path.stat().st_size!=f.size:
                raise ZAMError("Файл загружен не полностью.")
            paths.append(path)
        return paths

    @loader.owner
    async def zskillcmd(self,message):
        """Навыки — add, github, confirm, repo URL, install код номера, del."""
        await self._handle(message,"skill")

    @loader.owner
    async def zexportcmd(self,message):
        """Создать файл из текста — .zexport pdf|docx|pptx текст."""
        await self._handle(message,"export")

    @loader.owner
    async def zamcmd(self,message):
        """Настройки Zetta. Для текстового режима — .zam text."""
        await self._handle(message,"status")

    @loader.owner
    async def zstopcmd(self,message):
        """Остановить активный запрос в текущей теме."""
        await self._handle(message,"stop")
    zstopcmd.alias="stop"

    @loader.owner
    async def zaicmd(self,message):
        """Задай вопрос или ответь на сообщение."""
        await self._handle(message,"ask")

    @loader.owner
    async def zcodecmd(self,message):
        """Запрос к модели для программирования."""
        await self._handle(message,"code")

    @loader.owner
    async def zmodelcmd(self,message):
        """Выбери модель чата."""
        await self._handle(message,"model")

    @loader.owner
    async def zroutecmd(self,message):
        """Выбор модели для задачи."""
        await self._handle(message,"route")

    @loader.owner
    async def zclearcmd(self,message):
        """Удали историю текущего диалога."""
        await self._handle(message,"clear")

    @loader.owner
    async def zcontextcmd(self,message):
        """Посмотри или измени размер окна."""
        await self._handle(message,"context")

    @loader.owner
    async def zcompactcmd(self,message):
        """Сверни старые сообщения в выдержки."""
        await self._handle(message,"compact")

    @loader.owner
    async def zmemorycmd(self,message):
        """Посмотри профиль и закреплённые факты."""
        await self._handle(message,"memory")

    @loader.owner
    async def zremembercmd(self,message):
        """Обнови профиль основной моделью без истории диалога."""
        await self._handle(message,"remember")

    @loader.owner
    async def zforgetcmd(self,message):
        """Удали факт по номеру или профиль через .zforget profile."""
        await self._handle(message,"forget")

    @loader.owner
    async def zrolecmd(self,message):
        """Создай или выбери персону."""
        await self._handle(message,"role")

    @loader.owner
    async def znewcmd(self,message):
        """Создай именованный диалог."""
        await self._handle(message,"new")

    @loader.owner
    async def zsessionscmd(self,message):
        """Посмотри список диалогов."""
        await self._handle(message,"sessions")

    @loader.owner
    async def zusecmd(self,message):
        """Переключись на диалог по имени."""
        await self._handle(message,"use")

    @loader.owner
    async def zfindcmd(self,message):
        """Найди слово в архиве текущего диалога."""
        await self._handle(message,"find")

    @loader.owner
    async def zstatscmd(self,message):
        """Посмотри статистику локальных запросов."""
        await self._handle(message,"stats")

    @loader.owner
    async def rewritecmd(self,message):
        """Ответь на текст и задай стиль."""
        await self._handle(message,"rewrite")

    @loader.owner
    async def translatecmd(self,message):
        """Ответь на текст и укажи язык."""
        await self._handle(message,"translate")
