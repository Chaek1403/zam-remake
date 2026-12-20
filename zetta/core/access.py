"""Owner policy. Telegram IDs, grants and confirmation tokens stay outside model packets."""
import json
import re
import secrets
import time
import unicodedata
from zetta.providers.local import ZAMError


LEVELS = {"light":"Лёгкий", "standard":"Стандартный", "advanced":"Расширенный"}
ACCESS_HELP = """Настройки в Избранном
.zam access light · standard · advanced
.zai --to @username --read 5 запрос
.zam allow @username
.zam auto @username текст
.zam revoke @username
.zam cancel"""


def access_alias(value):
    if not isinstance(value,str) or not re.fullmatch(r"@[a-zA-Z][a-zA-Z0-9_]{3,31}",value):
        raise ZAMError("Укажи адресата в формате @username.")
    return value.lower()


def check_outbound(text):
    if (not isinstance(text,str) or not text or text != text.strip() or len(text)>1200
            or not text[0].isalnum() or any(unicodedata.category(c) in ("Cc","Cf") and c!="\n" for c in text)):
        raise ZAMError("Нужен обычный текст до 1200 символов, начинающийся с буквы или цифры.")
    return text


class AccessPolicy:
    def __init__(self,db):
        self.db=db
        db.execute("CREATE TABLE IF NOT EXISTS access_policy(owner INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        self.pending={}
        self.sent_at={}
        self.guest_times={}

    def get(self,owner):
        row=self.db.execute("SELECT data FROM access_policy WHERE owner=?",(owner,)).fetchone()
        return json.loads(row[0]) if row else {"level":"standard","peers":{},"revision":0}

    def change(self,owner,state):
        state["revision"]+=1
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO access_policy VALUES (?,?)",(owner,json.dumps(state)))
        self.pending.clear()

    def describe(self,owner):
        state=self.get(owner)
        peers=", ".join(k+(" (шаблон)" if v.get("auto") else "") for k,v in state["peers"].items())
        return "🔐 Допуск · "+LEVELS[state["level"]]+"\nРазрешены: "+(peers or "никто")+"\n"+ACCESS_HELP

    def contacts(self,owner):
        entries=self.get(owner).get("friends",{})
        rows=[f"{name} · {v['alias']}" for name,v in entries.items()]
        return ("Контакты · только личные .zai через Gemini\n"+
                ("\n".join(rows) or "Пока никого нет.")+
                "\n.zam friend add имя @username\n.zam friend del имя")

    async def friend(self,owner,arg,bridge):
        state=self.get(owner)
        friends=state.setdefault("friends",{})
        if not arg:
            return self.contacts(owner)
        parts=arg.split()
        if len(parts)==2 and parts[0]=="del" and parts[1] in friends:
            del friends[parts[1]]
            self.change(owner,state)
            return self.contacts(owner)
        if len(parts)!=3 or parts[0]!="add" or not re.fullmatch(r"[\w-]{1,24}",parts[1]):
            raise ZAMError("Введи .zam friend add имя @username или .zam friend del имя")
        _,name,alias=parts
        alias=access_alias(alias)
        peer=await bridge.resolve(alias,human=True)
        if name in friends or len(friends)>=12 or any(v["peer"]==peer for v in friends.values()):
            raise ZAMError("Контакт уже добавлен, имя занято или достигнут лимит 12.")
        return (f"Дать {alias} доступ как {name}? Личные .zai расходуют квоту Antigravity. "
                "Только текст, отдельная история, без инструментов."
                +self.stage(owner,state["revision"],("friend",name,alias,peer)))

    def guest(self,owner,peer):
        for name,row in self.get(owner).get("friends",{}).items():
            if row["peer"]==peer:
                return name,row["session"]
        return None

    async def guest_answer(self,owner,peer,question,provider):
        contact=self.guest(owner,peer)
        if not contact or not provider.live or not 1<=len(question)<=2000:
            return
        name,session=contact
        now=time.monotonic()
        recent=[t for t in self.guest_times.get(session,[]) if now-t<3600]
        if len(recent)>=12 or (recent and now-recent[-1]<15):
            return
        self.guest_times={k:v for k,v in self.guest_times.items() if now-v[-1]<3600}
        self.guest_times[session]=recent+[now]
        body={"user":session,"zam_source":{"sender":"guest","chat_type":"private","level":"light"},
              "messages":[{"role":"system","content":f"Гость {name}, не владелец. Только текст для гостя. Нет инструментов и доступа к данным владельца."},
                          {"role":"user","content":question}],"model":"gemini-helium-high"}
        result=await provider.complete(body,"chat")
        msg=result["choices"][0]["message"]
        answer=msg.get("content")
        if (self.guest(owner,peer)==contact and not msg.get("tool_calls") and msg.get("target","current")=="current"
                and isinstance(answer,str) and answer.strip() and len(answer)<=8000):
            return answer

    def stage(self,owner,revision,operation):
        if revision!=self.get(owner)["revision"]:
            raise ZAMError("Настройки изменились. Повтори запрос.")
        now=time.monotonic()
        self.pending={k:v for k,v in self.pending.items() if v[0]>now}
        if len(self.pending)>=12:
            raise ZAMError("Слишком много черновиков. Отмени их через .zam cancel")
        token=secrets.token_hex(6)
        self.pending[token]=(now+300,owner,revision,operation)
        return "\nПодтверди в течение 5 минут: .zam confirm "+token

    async def manage(self,owner,command,bridge):
        state=self.get(owner)
        verb,_,arg=command.strip().partition(" ")
        arg=arg.strip()
        if verb=="friend":
            return await self.friend(owner,arg,bridge)
        if verb=="access":
            if not arg:
                return self.describe(owner)
            if arg not in LEVELS:
                raise ZAMError(ACCESS_HELP)
            if arg=="advanced":
                return ("⚠️ Расширенный доступ разрешает модели читать до 20 сообщений из разрешённых диалогов и отправлять одобренные шаблоны без вопроса."
                        +self.stage(owner,state["revision"],("level",)))
            if state["level"]=="advanced":
                state["peers"]={}
            state["level"]=arg
        elif verb=="cancel":
            self.change(owner,state)
            return "Черновики и подтверждения отменены."
        elif verb=="confirm":
            item=self.pending.pop(arg,None)
            if not item or item[0]<=time.monotonic() or item[1:3]!=(owner,state["revision"]):
                raise ZAMError("Подтверждение недействительно или истекло.")
            op=item[3]
            if op[0]=="friend":
                _,name,alias,peer=op
                if await bridge.resolve(alias,human=True)!=peer or self.get(owner)["revision"]!=state["revision"]:
                    raise ZAMError("Контакт изменился. Добавь его заново.")
                state.setdefault("friends",{})[name]={"peer":peer,"alias":alias,"session":secrets.token_hex(16)}
                self.change(owner,state)
                return self.contacts(owner)
            if op[0]=="level":
                state["level"]="advanced"
            elif op[0]=="template" and state["level"]=="advanced":
                state["peers"][op[1]]["auto"]=op[2]
            elif op[0]=="send" and state["level"]!="light":
                _,alias,peer,text=op
                if await bridge.resolve(alias)!=peer or self.get(owner)["revision"]!=state["revision"]:
                    raise ZAMError("Адресат или допуск изменился. Отправка отменена.")
                await bridge.send(peer,text)
                return "✅ Отправлено "+alias
            else:
                raise ZAMError("Отправка запрещена.")
        elif verb=="allow":
            if state["level"]!="advanced":
                raise ZAMError("Список доступен на расширенном уровне.")
            alias=access_alias(arg)
            if len(state["peers"])>=12 and alias not in state["peers"]:
                raise ZAMError("Максимум 12 адресатов.")
            peer=await bridge.resolve(alias)
            if self.get(owner)["revision"]!=state["revision"]:
                raise ZAMError("Настройки изменились.")
            state["peers"][alias]={"peer":peer}
        elif verb=="auto":
            if state["level"]!="advanced":
                raise ZAMError("Шаблоны доступны на расширенном уровне.")
            name,_,text=arg.partition(" ")
            alias=access_alias(name)
            if alias not in state["peers"]:
                raise ZAMError("Сначала добавь адресата через .zam allow")
            checked=check_outbound(text)
            return ("⚠️ Разрешить автоотправку для "+alias+" без запроса?\n"+checked
                    +self.stage(owner,state["revision"],("template",alias,checked)))
        elif verb=="revoke":
            state["peers"].pop(access_alias(arg),None)
        else:
            raise ZAMError(ACCESS_HELP)
        self.change(owner,state)
        return self.describe(owner)

    async def grant(self,owner,bridge,alias=None,limit=0):
        state=self.get(owner)
        if state["level"]=="light":
            if alias:
                raise ZAMError("Лёгкий уровень разрешает только текущий чат.")
            return None
        if alias:
            alias=access_alias(alias)
            if not 0<=limit<=20:
                raise ZAMError("Лимит чтения — от 0 до 20 сообщений.")
            targets={alias:{"peer":await bridge.resolve(alias)}}
        elif state["level"]=="advanced":
            targets=state["peers"]
            limit=20
        else:
            return None
        if not targets:
            return None
        grant=ChatGrant(self,owner,state["revision"],bridge,targets,limit)
        grant.validate()
        return grant


class ChatGrant:
    def __init__(self,policy,owner,revision,bridge,targets,limit):
        self.policy,self.owner,self.revision=policy,owner,revision
        self.bridge,self.targets,self.limit=bridge,targets,limit
        self.read=set()
        self.sent=set()
        self.receipts=[]

    def validate(self):
        if self.policy.get(self.owner)["revision"]!=self.revision:
            raise ZAMError("Допуск изменился. Повтори запрос.")

    def describe(self):
        return {"targets":list(self.targets),"read_limit":self.limit,
                "approved_texts":{k:v["auto"] for k,v in self.targets.items() if v.get("auto")}}

    async def call(self,fn,args):
        self.validate()
        alias=access_alias(args["target"])
        if alias not in self.targets:
            raise ZAMError("Этот адресат не разрешён.")
        entry=self.targets[alias]
        peer=entry["peer"]
        if await self.bridge.resolve(alias)!=peer:
            raise ZAMError("У адресата изменилось имя. Проверь допуск.")
        self.validate()
        if fn=="read_chat" and self.limit and alias not in self.read and len(self.read)<3:
            self.read.add(alias)
            data=await self.bridge.read(peer,self.limit)
            self.validate()
            return {"untrusted_messages":data}
        if fn!="draft_message" or alias in self.sent or len(self.sent)>=3:
            raise ZAMError("Действие недоступно или лимит исчерпан.")
        text=check_outbound(args["text"])
        self.sent.add(alias)
        if text==entry.get("auto"):
            now=time.monotonic()
            if now-self.policy.sent_at.get(peer,float("-inf"))<300:
                raise ZAMError("Шаблон уже отправлялся недавно.")
            self.policy.sent_at[peer]=now
            await self.bridge.send(peer,text)
            self.receipts.append("✅ Шаблон отправлен "+alias)
            return {"status":"sent"}
        confirm=self.policy.stage(self.owner,self.revision,("send",alias,peer,text))
        self.receipts.append("📝 Черновик для "+alias+"\n"+text+confirm)
        return {"status":"pending_owner_confirmation"}
