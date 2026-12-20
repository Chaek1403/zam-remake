"""Topic-local reference texts. Only matching passages go to the model."""
import re
import tempfile
from pathlib import Path
from zetta.providers.local import ZAMError


class Knowledge:
    def __init__(self,db,scope):
        self.db,self.scope=db,scope
        db.execute("""CREATE TABLE IF NOT EXISTS knowledge(
            id INTEGER PRIMARY KEY AUTOINCREMENT,scope TEXT NOT NULL,title TEXT NOT NULL,
            body TEXT NOT NULL,UNIQUE(scope,title))""")

    def entries(self):
        return self.db.execute("SELECT id,title,length(body) FROM knowledge WHERE scope=? ORDER BY id",
                               (self.scope,)).fetchall()

    def listing(self):
        rows=[f"{i} · {name} ({n} зн.)" for i,name,n in self.entries()]
        return ("База знаний темы\n"+("\n".join(rows) or "Пока пусто.")+
                "\n.zam kb add название — ответ на текст или один документ"
                "\n.zam kb find запрос\n.zam kb del номер")

    async def manage(self,cmd,quote,paths,scratch,extract):
        verb,_,value=cmd.strip().partition(" ")
        value=value.strip()
        if not verb or verb=="list":
            return self.listing()
        if verb=="find" and value:
            hits=self.search(value)
            return "\n\n".join(f'[{h["id"]}] {h["title"]}\n{h["passage"]}' for h in hits) or "Совпадений нет."
        if verb=="del" and re.fullmatch("[0-9]{1,15}",value):
            with self.db:
                n=self.db.execute("DELETE FROM knowledge WHERE scope=? AND id=?",
                                  (self.scope,int(value))).rowcount
            return "Материал удалён из базы темы." if n else "Материал не найден."
        if verb!="add" or len(paths)>1 or not re.fullmatch(r"[\w .()—-]{1,80}",value):
            raise ZAMError("Ответь на один файл или сообщение командой .zam kb add название (до 80 символов).")
        rows=self.entries()
        if len(rows)>=32 or any(name.casefold()==value.casefold() for _,name,_ in rows):
            raise ZAMError("Название занято или достигнут лимит 32 материалов.")
        body=quote.strip()
        if paths:
            with tempfile.TemporaryDirectory(dir=scratch,prefix="job-") as tmp:
                await extract(Path(tmp),{"input":str(paths[0].resolve())})
                body=(Path(tmp)/"output.txt").read_text("utf-8").strip()
        if not body or "\x00" in body or len(body)>250000 or sum(r[2] for r in rows)+len(body)>1500000:
            raise ZAMError("Нужен текст до 250 000 символов. В базе темы помещается 1,5 млн символов.")
        with self.db:
            ident=self.db.execute("INSERT INTO knowledge(scope,title,body) VALUES(?,?,?)",
                                  (self.scope,value,body)).lastrowid
        return f"✅ В базе темы · {ident} · {value} ({len(body)} зн.)"

    def search(self,query):
        if not isinstance(query,str) or not 1<=len(query)<=200:
            raise ZAMError("Для поиска введи до 200 символов.")
        terms=set(re.findall(r"\w+",query.casefold())[:12])
        terms={t[:6] if len(t)>6 and re.match("[а-яё]",t) else t for t in terms if len(t)>1 or t.isdigit()}
        if not terms:
            return []
        hits=[]
        for ident,title,body in self.db.execute("SELECT id,title,body FROM knowledge WHERE scope=?",(self.scope,)):
            for offset in range(0,len(body),750):
                passage=body[offset:offset+900]
                folded=passage.casefold()
                count=sum(t in folded for t in terms)
                if not count and (offset or not any(t in title.casefold() for t in terms)):
                    continue
                score=count*3+5*(query.casefold() in folded)+sum(t in title.casefold() for t in terms)
                hits.append((score,ident,offset,title,passage))
        results=[]
        for _,ident,offset,title,passage in sorted(hits,key=lambda h:-h[0]):
            if any(r["id"]==ident and abs(offset-r["offset"])<=750 for r in results):
                continue
            results.append(dict(id=ident,title=title,offset=offset,passage=passage))
            if len(results)==3:
                break
        return results
