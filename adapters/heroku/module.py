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
from zetta.core.delivery import deliver, render_html

__version__ = (0,4,0)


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

    async def on_unload(self):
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
        choices=[]
        if action=="route_for":
            text=f"📝 Выбери модель для {value}:"
            choices=[btn(m,"route",value+" "+m) for m in await self.agent.provider.models()]
            rows=[]
        elif action=="ask_clear":
            name=self.agent.memory.load(json.dumps(scope))["current"]
            text=f"🤔 Очистить историю диалога {name}?\nРоль и закреплённые факты сохранятся."
            rows=[[btn("Очистить","clear",name,"danger"),btn("Отмена","status")]]
        elif action=="facts":
            text="📝 Память чата\n.zremember <факт>\n.zforget <номер>\n.zmemory — показать факты в чате\n.zfind <текст> — поиск по истории"
            rows=[]
        elif action=="commands":
            text=("💬 Команды Zetta AI Models\n.zai <запрос>\n.zcode <задача>\n"
                  ".rewrite <инструкция>\n.translate <язык>\n.zskill · .zexport pdf|docx|pptx текст\n.zai по reply на документ или альбом\n\nДля перевода и правки ответь на сообщение.\n.help ZAM — все команды")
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
                choices=[btn(m,"model",m) for m in await self.agent.provider.models()]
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

    async def _handle(self,message,action):
        if not owner_command(message.out,message.sender_id,self.tg_id):
            return
        scope=(self.tg_id,message.chat_id,utils.get_topic(message) or 0)
        text=(utils.get_args_raw(message) or "").strip()
        quote=""
        original=None
        try:
            if action=="status" and text!="text" and getattr(self.inline,"init_complete",False) is True:
                try:
                    title,keys=await self._menu(scope)
                    if await self.inline.form(text=title,message=message,reply_markup=keys,
                                              force_me=True,manual_security=True,ttl=900,silent=True):
                        return
                except Exception as exc:
                    print("ZAM menu:",type(exc).__name__,flush=True)
            if action in ("ask","code","translate","rewrite","role","skill","export") and message.is_reply:
                original=await message.get_reply_message()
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
                if action in ("ask","code") and getattr(original,"document",None):
                    paths=await asyncio.wait_for(self._documents(original,Path(tmp)),90)
                response=await self.agent.run(scope,action,text,quote,paths)
        except ZAMError as exc:
            response=plan(str(exc))
        except Exception as exc:
            print("ZAM error:",type(exc).__name__,flush=True)
            response=plan("⚠️ Не удалось выполнить команду. Попробуй ещё раз.")
        await deliver(message,response)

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
        """Навыки — список, add по reply на SKILL.md, github, confirm, del."""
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
        """Посмотри закреплённые факты."""
        await self._handle(message,"memory")

    @loader.owner
    async def zremembercmd(self,message):
        """Запомни факт в этой теме."""
        await self._handle(message,"remember")

    @loader.owner
    async def zforgetcmd(self,message):
        """Удали закреплённый факт по номеру."""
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
