"""Saved models belong to one owner database. IDs never get recycled."""
import os
import json
import re
import stat
from pathlib import Path
from zetta.providers.local import ZAMError

ENDPOINTS = {
    "openai":"https://api.openai.com/v1/chat/completions",
    "anthropic":"https://api.anthropic.com/v1/messages",
    "openrouter":"https://openrouter.ai/api/v1/chat/completions",
    "deepseek":"https://api.deepseek.com/chat/completions",
    "google":"https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
    "qwen":"https://{workspace}/compatible-mode/v1/chat/completions",
}
RATES = {
    "deepseek:deepseek-flash":"0.15–0.30 / 0.60–1.20 (зависит от времени)",
    "deepseek:deepseek-v4-pro":"0.66–1.32 / 1.98–3.96 (зависит от времени)",
    "anthropic:claude-haiku-4-5":"1 / 5",
    "anthropic:claude-haiku-4-5-20251001":"1 / 5",
    "openai:gpt-6.2-astra":"24 / 120 (короткий контекст), 48 / 240 (длинный)",
    "openai:gpt-6.2-sol":"6 / 30 (короткий контекст), 12 / 60 (длинный)",
}


def rate_notice(route):
    if route not in RATES:
        return "Цена неизвестна. Запрос может быть платным."
    return "Справочно на 20.12.2026, USD за 1 млн токенов без кэша, вход / выход: "+RATES[route]


def validate_route(route):
    vendor,_,model=route.partition(":")
    if (vendor not in ENDPOINTS or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:@+-]{0,95}",model)
            or ".." in model or model.startswith(("sk-","AIza","sk_"))):
        raise ZAMError("Проверь провайдера и ID модели. Ключи в Telegram вводить нельзя.")
    return route


class ModelCatalog:
    def __init__(self,db):
        self.db=db
        db.execute("CREATE TABLE IF NOT EXISTS models(id INTEGER PRIMARY KEY AUTOINCREMENT, route TEXT UNIQUE)")

    def rows(self):
        return dict(self.db.execute("SELECT id,route FROM models ORDER BY id"))

    def listing(self):
        return "\n".join(f"{i} · {route}" for i,route in self.rows().items())

    def add(self,route):
        validate_route(route)
        rows=self.rows()
        if route not in rows.values():
            if len(rows)>=20:
                raise ZAMError("Лимит 20 моделей.")
            with self.db:
                self.db.execute("INSERT INTO models(route) VALUES (?)",(route,))
        return next(i for i,v in self.rows().items() if v==route)

    def resolve(self,name,local=()):
        rows=self.rows()
        if name in local:
            return name,True
        if name.isdecimal():
            if len(name)>10 or int(name) not in rows:
                raise ZAMError("Нет модели с таким номером. Проверь .zam")
            return rows[int(name)],True
        if name in rows.values():
            return name,True
        matches=[v for v in rows.values() if v.partition(":")[2]==name]
        if len(matches)>1:
            raise ZAMError("Несколько провайдеров. Укажи номер из .zam")
        if matches:
            return matches[0],True
        if name.partition(":")[0] in ENDPOINTS and ":" in name:
            return validate_route(name),False
        vendor="openrouter" if "/" in name else next((v for key,v in (
            ("gpt-","openai"),("claude-","anthropic"),("deepseek-","deepseek"),
            ("gemini-","google"),("qwen","qwen")) if name.lower().startswith(key)),None)
        if not vendor:
            raise ZAMError("Укажи провайдера явно, например openrouter:автор/модель")
        return validate_route(vendor+":"+name),False


def provider_credentials(vendor):
    endpoint=ENDPOINTS[vendor]
    path=Path.home()/".config/zam/providers.json"
    config={}
    if path.exists():
        try:
            with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)) as f:
                info=os.fstat(f.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid()
                        or info.st_mode & 0o077 or info.st_size>32768):
                    raise ValueError
                config=json.load(f)
                if not isinstance(config,dict):
                    raise ValueError
        except (ValueError,OSError):
            raise ZAMError("Проверь ~/.config/zam/providers.json и права 0600.") from None
    key=os.getenv("ZAM_"+vendor.upper()+"_KEY") or config.get(vendor)
    if not isinstance(key,str) or not re.fullmatch(r"[!-~]{6,1024}",key):
        raise ZAMError(f"Нет ключа {vendor}. Добавь его локально в ~/.config/zam/providers.json")
    if vendor=="qwen":
        host=os.getenv("ZAM_QWEN_HOST") or config.get("qwen_host","")
        if not isinstance(host,str) or not re.fullmatch(r"[a-z0-9-]+\.(?:ap-southeast-1|us-east-1|ap-northeast-1|cn-beijing|cn-hongkong)\.maas\.aliyuncs\.com",host):
            raise ZAMError("Укажи qwen_host из настроек Alibaba Cloud.")
        endpoint=endpoint.format(workspace=host)
    return endpoint,key
