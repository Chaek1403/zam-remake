from zetta.skills.repositories import SkillRepo
import json
import re
import aiohttp
from pathlib import Path
from zetta.providers.local import ZAMError
from zetta.storage.workspace import write_private

if "BUILTINS" not in globals():
    BUILTINS = {p.parent.name:p.read_text("utf-8") for p in
                (Path(__file__).resolve().parents[2]/"builtin_skills").glob("*/SKILL.md")}


def parse_skill(raw):
    # Parse only the two text fields we consume. Never evaluate YAML tags.
    raw=raw.replace("\r\n","\n")
    error="Нужен SKILL.md до 16 КиБ с полями name, description и текстом инструкции."
    if not raw.startswith("---\n") or "\x00" in raw or len(raw.encode())>16384:
        raise ZAMError(error)
    header,sep,body=raw[4:].partition("\n---\n")
    if not sep or not body.strip():
        raise ZAMError(error)
    fields={}
    key=None
    for line in header.splitlines():
        if line.startswith((" ","\t")) and key=="description":
            fields[key]+=" "+line.strip()
        elif line and not line.startswith((" ","\t","#")):
            key,colon,value=line.partition(":")
            if key in ("name","description"):
                if key in fields or not colon:
                    raise ZAMError(error)
                fields[key]=value.strip()
    name=fields.get("name","").strip("\"'")
    desc=re.sub(r"^[>|][-+]?\s*","",fields.get("description","")).strip().strip("\"'")
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,47}",name) or not desc:
        raise ZAMError(error)
    return name,desc[:240],body


class Skills:
    def __init__(self, folder):
        self.folder = folder
        self.repo = SkillRepo(folder)

    def catalog(self):
        entries = {key:parse_skill(raw)[1] for key,raw in BUILTINS.items()}
        for path in self.folder.glob("*.md"):
            if path.is_symlink() or path.stem in BUILTINS or path.stat().st_size>16384:
                continue
            try:
                name, desc, _ = parse_skill(path.read_text("utf-8"))
                if name == path.stem:
                    entries[name] = desc
            except (UnicodeError,ZAMError):
                continue
        for name,item in self.repo.read().items():
            entries.setdefault(name,parse_skill(item["raw"])[1])
        return entries

    def load(self, name):
        if name not in self.catalog():
            raise ZAMError("Навык не найден. Посмотри .zskill")
        raw = BUILTINS.get(name) or self.repo.read().get(name,{}).get("raw") or (self.folder / (name+".md")).read_text("utf-8")
        return parse_skill(raw)[2]

    async def manage(self, text, raw):
        if not text:
            return "Навыки\n"+"\n".join(f"{k} — {v}" for k,v in self.catalog().items())+"\n.zskill add · .zskill del имя · .zai @имя запрос"
        if text.startswith(("repo ","install ")):
            return await self.repo.manage(text,self.catalog(),parse_skill)
        if text.startswith("github "):
            m = re.fullmatch(r"github ([\w-]+/[\w.-]+) ([a-f0-9]{40}) ((?:[\w-]+/)*SKILL\.md)",text,re.ASCII)
            if not m:
                raise ZAMError(".zskill github owner/repo полный_SHA путь/SKILL.md")
            if m[1].split("/")[1] in (".",".."):
                raise ZAMError("Проверь имя репозитория.")
            url = f"https://raw.githubusercontent.com/{m[1]}/{m[2]}/{m[3]}"
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10),auto_decompress=False) as http:
                async with http.get(url,allow_redirects=False,headers={"Accept-Encoding":"identity"}) as resp:
                    if resp.status!=200:
                        raise ZAMError("Не удалось получить SKILL.md с GitHub.")
                    data=bytearray()
                    async for chunk in resp.content.iter_chunked(4096):
                        data.extend(chunk)
                        if len(data)>16384:
                            raise ZAMError("Файл больше 16 КБ.")
                    raw=data.decode("utf-8-sig")
            raw=raw.replace("\r\n","\n")
            name,desc,_=parse_skill(raw)
            if name in self.catalog() or len(self.catalog())>=24:
                raise ZAMError("Имя занято или достигнут лимит навыков.")
            write_private(self.folder/"pending",raw)
            import hashlib
            code=hashlib.sha256(raw.encode()).hexdigest()[:12]
            return f"{name} — {desc}\n{url}\nТолько SKILL.md, без запуска кода. Проверь файл перед установкой.\n.zskill confirm {code}"
        if text.startswith("confirm ") and (self.folder/"pending").is_file():
            import hashlib
            raw=(self.folder/"pending").read_text("utf-8")
            if text!="confirm "+hashlib.sha256(raw.encode()).hexdigest()[:12]:
                raise ZAMError("Код не совпадает.")
        elif text.startswith("del "):
            name=text[4:]
            if name not in self.catalog() or name in BUILTINS:
                raise ZAMError("Укажи название своего навыка.")
            if not self.repo.remove(name):
                (self.folder/(name+".md")).unlink()
            return "Навык удалён."
        elif text!="add":
            raise ZAMError("Ответь на SKILL.md командой .zskill add")
        name,_,_=parse_skill(raw)
        if name in self.catalog() or len(self.catalog())>=24:
            raise ZAMError("Имя занято или достигнут лимит навыков.")
        write_private(self.folder/(name+".md"),raw)
        if text.startswith("confirm "):
            (self.folder/"pending").unlink()
        return "Навык добавлен — "+name
