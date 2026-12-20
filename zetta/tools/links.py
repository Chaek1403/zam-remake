"""One owner-supplied HTTPS link per turn. No model-supplied destinations."""
import asyncio
import json
import ipaddress
import re
import socket
from html.parser import HTMLParser
from urllib.parse import urlsplit
import aiohttp
from zetta.providers.local import ZAMError


class PublicResolver(aiohttp.abc.AbstractResolver):
    async def resolve(self, host, port=0, family=socket.AF_INET):
        rows = await asyncio.get_running_loop().getaddrinfo(
            host, port, family=socket.AF_INET, type=socket.SOCK_STREAM)
        result = []
        for _, _, proto, _, (address, _) in rows:
            ip = ipaddress.ip_address(address)
            if (not ip.is_global or ip.is_multicast or ip.is_reserved or address=="168.63.129.16"
                    or ip in ipaddress.ip_network("192.0.0.0/24")):
                raise ZAMError("Доступны только публичные адреса.")
            result.append(dict(hostname=host, host=address, port=port, family=socket.AF_INET,
                               proto=proto, flags=socket.AI_NUMERICHOST))
        return result

    async def close(self):
        pass


class PageText(HTMLParser):
    def __init__(self,anchor=''):
        super().__init__()
        self.parts = []
        self.hidden = 0
        self.anchor = anchor

    def handle_starttag(self, tag, attrs):
        if self.anchor and dict(attrs).get("id")==self.anchor:
            self.parts.clear()
            self.anchor=""
        if tag in ("script","style","noscript","svg","template"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("script","style","noscript","svg","template") and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


async def fetch_public(url, commit=False, *, rss=False, inventory=False):
    connector = aiohttp.TCPConnector(resolver=PublicResolver(), family=socket.AF_INET)
    async with aiohttp.ClientSession(connector=connector, trust_env=False, auto_decompress=False,
            timeout=aiohttp.ClientTimeout(total=10)) as http:
        headers={"Accept-Encoding":"identity","User-Agent":"ZAM/1.0"}
        if commit:
            headers["Accept"]="application/vnd.github.sha"
        async with http.get(url, headers=headers, allow_redirects=False) as resp:
            if resp.status!=200 or resp.headers.get("Content-Encoding","identity")!="identity":
                raise ZAMError("Страница недоступна. Проверь прямую ссылку без редиректа.")
            if rss and resp.content_type not in ("text/xml","application/xml","application/rss+xml"):
                raise ZAMError("Некорректный формат ответа поиска.")
            if not commit and not rss and not inventory and resp.content_type not in ("text/html","text/plain","text/markdown","application/json"):
                raise ZAMError("Поддерживаются HTML, текст, Markdown и JSON.")
            data=bytearray()
            async for block in resp.content.iter_chunked(8192):
                data.extend(block)
                if len(data)>524288:
                    raise ZAMError("Страница больше 512 КиБ.")
            if inventory:
                return bytes(data)
            text=data.decode("utf-8-sig")
            if resp.content_type=="text/html":
                page=PageText(urlsplit(url).fragment)
                page.feed(text)
                page.close()
                text=" ".join(" ".join(page.parts).split())
            return text.strip()


class OwnerLink:
    def __init__(self,text):
        self.used=False
        self.receipt=""
        self.name=None
        links=re.findall(r'https://[^\s<>"\x27]+',text)
        if len(links)!=1:
            return
        self.url=links[0].rstrip(".,!?)")
        try:
            host=urlsplit(self.url).netloc
        except ValueError:
            return
        # Literal IPs can bypass aiohttp's resolver. Require an ASCII DNS name.
        if (len(self.url)>1500 or "\\" in self.url or
                not re.fullmatch(r"(?:[a-zA-Z0-9-]{1,63}\.)+[a-zA-Z]{2,63}",host)):
            return
        self.github=re.fullmatch(
            r"https://(?:github\.com/([\w-]+/[\w-][\w.-]*)/blob|raw\.githubusercontent\.com/([\w-]+/[\w-][\w.-]*))/"
            r"([\w-][\w.-]{0,99})/((?:[\w-]+/)*SKILL\.md)",self.url,re.ASCII)
        self.repo=bool(re.fullmatch(r"https://github\.com/[\w-]+/[\w-][\w.-]*(?:/tree/[\w-][\w.-]*(?:/[\w-]+)*)?/?",self.url,re.ASCII))
        self.name="github_skill" if self.github else "github_skills" if self.repo else "read_web"

    async def call(self,skills):
        if self.used or not self.name:
            raise ValueError
        self.used=True
        try:
            if self.repo:
                self.receipt=await skills.manage("repo "+self.url,"")
                return {"status":"pending_owner_selection","catalog":self.receipt.split("\nПроверь файлы.")[0][:2300]}
            if not self.github:
                text=await fetch_public(self.url)
                return {"untrusted_text":text[:5000],"truncated":len(text)>5000}
            first,second,ref,path=self.github.groups()
            repo=first or second
            if not re.fullmatch("[a-f0-9]{40}",ref):
                ref=await fetch_public(f"https://api.github.com/repos/{repo}/commits/{ref}",True)
                if not re.fullmatch("[a-f0-9]{40}",ref):
                    raise ZAMError("GitHub не вернул SHA коммита.")
            self.receipt=await skills.manage(f"github {repo} {ref} {path}","")
            return {"status":"pending_owner_confirmation","sha":ref}
        except ZAMError as exc:
            return {"error":str(exc)}
        except (aiohttp.ClientError,TimeoutError,asyncio.TimeoutError,OSError,ValueError):
            return {"error":"Не удалось прочитать ссылку."}


def sphinx_hits(data,terms):
    """Use the official Python object index for exact API names."""
    import zlib
    if not data.startswith(b"# Sphinx inventory version 2\n"):
        return []
    try:
        block=data.split(b"\n",4)[4]
        decoder=zlib.decompressobj()
        raw=decoder.decompress(block,6*1024**2)
        if not decoder.eof:
            return []
        lines=raw.decode().splitlines()
    except (IndexError,zlib.error,UnicodeError):
        return []
    needles=terms-{"python","documentation","docs","документация","как","пример","что","это"}
    matches=[]
    for line in lines:
        fields=line.split(" ",4)
        if len(fields)!=5 or not fields[1].startswith("py:"):
            continue
        name,kind,_,ref,_=fields
        parts=name.casefold().split(".")
        if parts[-1] not in needles or not re.fullmatch(r"[\w.]+",name):
            continue
        if not re.fullmatch(r"library/[a-zA-Z0-9_.-]+\.html(?:#[\w.$-]+)?",ref):
            continue
        target="https://docs.python.org/3/"+ref.replace("$",name)
        rank=len(needles.intersection(parts))
        matches.append((rank,dict(url=target,title="Python · "+name,snippet=kind)))
    return [item for _,item in sorted(matches,key=lambda pair:-pair[0])[:2]]


async def stack_excerpt(ident):
    """Read a question and its best voted answer from the public API."""
    base="https://api.stackexchange.com/2.3/questions/"+ident
    params="?site=stackoverflow&pagesize=1&filter=withbody"
    items=json.loads(await fetch_public(base+params)).get("items",[])
    if not items:
        return ""
    page=PageText()
    page.feed(items[0]["body"])
    text="Question: "+" ".join(page.parts)[:1300]
    if items[0].get("answer_count") and not items[0].get("backoff"):
        answers=json.loads(await fetch_public(base+"/answers"+params+"&sort=votes&order=desc")).get("items",[])
        if answers:
            page=PageText()
            page.feed(answers[0]["body"])
            text+="\nTop voted answer: "+" ".join(page.parts)[:2400]
    return text


class WebSearch:
    """Explicit search. Only the owner's search terms may leave the project."""
    def __init__(self,text):
        match=re.fullmatch(r"(?:--web|(?:найди|поищи) в интернете|поиск в интернете|search the web)[: ,]+(.+)",
                           text,re.I)
        self.query=match[1].strip() if match else ""
        self.used=False
        self.receipt=""
        self.results=[]
        self.opens=0

    async def search(self):
        from urllib.parse import urlencode
        from xml.etree.ElementTree import ParseError, fromstring
        if self.used or not self.query:
            raise ValueError
        self.used=True
        if len(self.query)>300 or "://" in self.query:
            raise ZAMError("Укажи поисковый запрос до 300 символов без ссылок.")
        url="https://www.bing.com/search?"+urlencode({"format":"rss","q":self.query})
        try:
            feed=await fetch_public(url,rss=True)
            if re.search(r"<!\s*(DOCTYPE|ENTITY)",feed,re.I):
                raise ValueError
            root=fromstring(feed)
            for item in root.findall("./channel/item"):
                target=item.findtext("link") or ""
                link=OwnerLink(target)
                if not link.name or link.url!=target or len(target)>400 or any(r["url"]==target for r in self.results):
                    continue
                self.results.append({"number":len(self.results)+1,"url":target,
                    "title":(item.findtext("title") or "")[:140],
                    "snippet":(item.findtext("description") or "")[:380]})
                if len(self.results)==20:
                    break
        except (ParseError,aiohttp.ClientError,OSError,asyncio.TimeoutError,ValueError,ZAMError):
            self.results=[]
        terms=set(re.findall(r"[а-яёa-z0-9_]{3,}",self.query.casefold()))
        def score(row):
            words=(row["title"]+" "+row["snippet"]+" "+row["url"]).casefold()
            return sum(t in words for t in terms)
        source="Bing"
        if (terms & {"python","javascript","typescript","rust","java","golang","php","asyncio","sql","linux"}
                and max(map(score,self.results),default=0)<min(len(terms),3)):
            from html import unescape
            words=[w for w in self.query.split() if w.casefold() not in
                   {"python","documentation","документация","пример","docs","как","найти"}]
            if words:
                try:
                    api="https://api.stackexchange.com/2.3/search/advanced?"
                    data=json.loads(await fetch_public(api+urlencode(dict(site="stackoverflow",q=" ".join(words),pagesize=5))))
                    for row in data.get("items",[])[:5]:
                        target=row["link"]
                        if re.fullmatch(r"https://stackoverflow\.com/questions/[0-9]+/[a-zA-Z0-9_-]+",target):
                            self.results.append(dict(url=target,title=unescape(row["title"])[:140],
                                                snippet=", ".join(row.get("tags",[]))[:180]))
                            source="Bing + Stack Overflow"
                except (aiohttp.ClientError,OSError,asyncio.TimeoutError,ValueError,KeyError,TypeError,ZAMError):
                    pass
        docs=[]
        if "python" in terms:
            try:
                index=await fetch_public("https://docs.python.org/3/objects.inv",inventory=True)
                docs=sphinx_hits(index,terms)
            except (aiohttp.ClientError,OSError,asyncio.TimeoutError,ValueError,ZAMError):
                pass
        if docs:
            source+=" + Python Docs"
        self.results=(docs+sorted(self.results,key=score,reverse=True))[:5]
        for number,row in enumerate(self.results,1):
            row["number"]=number
        if not self.results:
            raise ZAMError("Нет доступных HTTPS-результатов. Уточни запрос.")
        self.receipt=source+" · результаты поиска\n"+"\n".join(f'[{r["number"]}] {r["url"]}' for r in self.results[:3])
        return self.results

    async def open(self,number):
        if type(number)!=int or not 1<=number<=len(self.results):
            raise ValueError
        if self.opens>=2:
            return {"error":"Лимит двух страниц исчерпан. Заверши ответ."}
        self.opens+=1
        target=self.results[number-1]["url"]
        try:
            question=re.fullmatch(r"https://stackoverflow\.com/questions/([0-9]+)/[a-zA-Z0-9_-]+",target)
            if question:
                text=await stack_excerpt(question[1])
            else:
                text=await fetch_public(target)
            if not text:
                return {"error":"В источнике нет текста."}
            if target.startswith("https://docs.python.org/3/library/") and "#" in target:
                name=target.split("#",1)[1]
                for marker in ("class "+name+"(",name+"(",name.split(".")[-1]+"("):
                    pos=text.find(marker)
                    if pos>=0:
                        text=text[max(pos-100,0):]
                        break
        except (aiohttp.ClientError,OSError,asyncio.TimeoutError,ValueError,KeyError,TypeError,ZAMError):
            return {"error":"Страница недоступна, используй другой результат."}
        if number>3:
            self.receipt+=f"\n[{number}] {target}"
        return {"untrusted_text":text[:3800],"url":target}
