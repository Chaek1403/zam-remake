"""Import only Markdown instructions from a pinned public GitHub tree."""
import asyncio
import json
import re
import secrets
import time
import aiohttp
from zetta.providers.local import ZAMError
from zetta.storage.workspace import write_private
from zetta.tools.links import fetch_public


class SkillRepo:
    def __init__(self,folder):
        self.pending=folder/"repo-preview.json"
        self.installed=folder/"repo-installed.json"

    def read(self):
        if self.installed.is_symlink():
            raise ZAMError("Проверь каталог навыков.")
        return json.loads(self.installed.read_text("utf-8")) if self.installed.exists() else {}

    def remove(self,name):
        items=self.read()
        if name not in items:
            return False
        del items[name]
        write_private(self.installed,json.dumps(items,ensure_ascii=False))
        return True

    async def preview(self,url):
        match=re.fullmatch(r"https://github\.com/([\w-]+/[\w-][\w.-]*)(?:/tree/([\w-][\w.-]{0,99})((?:/[\w-]+)*))?/?",url,re.ASCII)
        if not match:
            raise ZAMError("Укажи https://github.com/автор/репозиторий или ссылку на папку /tree/ветка/путь.")
        repo,ref,folder=match.groups()
        prefix=(folder.strip("/")+"/") if folder else ""
        api="https://api.github.com/repos/"+repo
        sha=await fetch_public(api+"/commits/"+(ref or "HEAD"),True)
        if not re.fullmatch("[0-9a-f]{40}",sha):
            raise ZAMError("Не удалось определить коммит.")
        tree=json.loads(await fetch_public(api+"/git/trees/"+sha+"?recursive=1"))
        if tree.get("truncated"):
            raise ZAMError("GitHub вернул неполный каталог.")
        files=sorted(row["path"] for row in tree["tree"] if row.get("mode") in ("100644","100755")
                     and row["path"].startswith(prefix) and len(row["path"])<=180
                     and re.fullmatch(r"(?:[\w-]+/)*SKILL\.md",row["path"],re.ASCII)
                     and 0<row.get("size",0)<=16384)
        if not files:
            raise ZAMError("В этой папке нет подходящих SKILL.md до 16 КиБ.")
        if len(files)>60:
            raise ZAMError("Больше 60 навыков. Пришли ссылку на папку репозитория.")
        code=secrets.token_hex(6)
        write_private(self.pending,json.dumps(dict(repo=repo,sha=sha,files=files,code=code,expires=time.time()+900)))
        return (f"GitHub · https://github.com/{repo}/tree/{sha}\n"+
                "\n".join(f"{i} · {path}" for i,path in enumerate(files,1))+
                f"\nПроверь файлы. За 15 минут выбери до 8 номеров через пробел. Только Markdown.\n.zskill install {code} 1")

    async def install(self,args,catalog,parse):
        if not self.pending.is_file() or self.pending.is_symlink():
            raise ZAMError("Сначала открой каталог .zskill repo URL")
        data=json.loads(self.pending.read_text("utf-8"))
        if (not 2<=len(args)<=9 or args[0]!=data["code"] or time.time()>data["expires"]
                or not all(re.fullmatch("[1-9][0-9]?",s) and int(s)<=len(data["files"]) for s in args[1:])):
            raise ZAMError("Проверь код, номера и срок подтверждения.")
        items=self.read()
        added=[]
        for index in args[1:]:
            path=data["files"][int(index)-1]
            url=f'https://raw.githubusercontent.com/{data["repo"]}/{data["sha"]}/{path}'
            raw=await fetch_public(url)
            name,_,_=parse(raw)
            if name in catalog or name in items or len(catalog)+len(added)>=24:
                raise ZAMError(f"Невозможно добавить {name}. Проверь дубликаты и лимит 24 навыков.")
            items[name]=dict(raw=raw,url=url)
            added.append(name)
        if time.time()>data["expires"]:
            raise ZAMError("Истёк срок подтверждения.")
        write_private(self.installed,json.dumps(items,ensure_ascii=False))
        self.pending.unlink(missing_ok=True)
        return "✅ Добавлены навыки · "+", ".join(added)

    async def manage(self,text,catalog,parse):
        try:
            if text.startswith("repo "):
                return await self.preview(text[5:].strip())
            return await self.install(text.split()[1:],catalog,parse)
        except (aiohttp.ClientError,OSError,asyncio.TimeoutError,ValueError,KeyError,TypeError,AttributeError):
            raise ZAMError("GitHub недоступен или вернул неполный каталог. Проверь ссылку и лимиты.") from None
