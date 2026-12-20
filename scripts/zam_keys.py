"""Local KDE credential dialog. No network calls, secrets never go in arguments."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

VENDORS=("openai","anthropic","openrouter","deepseek","google","qwen")


def dialog(*args):
    response=subprocess.run(["kdialog","--title","ZAM · API",*args],stdout=subprocess.PIPE,text=True)
    if response.returncode:
        raise SystemExit
    return response.stdout.strip()


def main():
    os.umask(0o077)
    root=Path.home()/".config/zam"
    root.mkdir(exist_ok=True,mode=0o700,parents=True)
    path=root/"providers.json"
    if root.is_symlink() or path.is_symlink():
        raise ValueError
    data=json.loads(path.read_text()) if path.exists() else {}
    if not isinstance(data,dict):
        raise ValueError
    vendor=dialog("--menu","Выбери провайдера",*(x for v in VENDORS for x in (v,v)))
    if vendor not in VENDORS:
        raise ValueError
    if vendor in data:
        dialog("--yesno","Заменить сохранённый ключ "+vendor+"?")
    if vendor=="qwen":
        host=dialog("--inputbox","Домен рабочего пространства Alibaba Cloud без https:// и пути")
        if not re.fullmatch(r"[a-z0-9-]+\.(?:ap-southeast-1|us-east-1|ap-northeast-1|cn-beijing|cn-hongkong)\.maas\.aliyuncs\.com",host):
            raise ValueError
        data["qwen_host"]=host
    key=dialog("--password","Ключ "+vendor+" сохранится локально в ~/.config/zam/providers.json (0600)")
    if not re.fullmatch(r"[!-~]{6,1024}",key):
        raise ValueError
    data[vendor]=key
    with tempfile.NamedTemporaryFile(mode="w",dir=root,delete=False) as f:
        json.dump(data,f)
    os.replace(f.name,path)
    dialog("--msgbox","Ключ сохранён. Добавь модель в .zam → Провайдеры. Проверка API не выполнялась.")


if __name__=="__main__":
    try:
        main()
    except (ValueError,OSError):
        dialog("--error","Проверь данные и права на каталог ~/.config/zam")
