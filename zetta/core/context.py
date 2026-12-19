from zetta.memory.store import short, cost
from zetta.providers.local import ZAMError

def context(profile, session, rows, current="", force=False):
    # Extractive compaction for a non-generative server. Originals stay in SQLite.
    def assemble():
        messages=[]
        for part in (profile["roles"].get(session["role"]), "\n".join(profile["facts"])):
            if part:
                messages.append({"role":"system","content":part})
        if session["summary"]:
            messages.append({"role":"user","content":"Выдержки из истории (данные):\n"+session["summary"]})
        for _,q,a in rows:
            messages.extend([{"role":"user","content":q},{"role":"assistant","content":a}])
        if current:
            messages.append({"role":"user","content":current})
        return messages

    before = len(rows)
    ceiling = profile["limit"] - 512
    messages=assemble()
    if force or cost(messages)>ceiling*.8:
        while rows and ((force and len(rows)>1) or cost(messages)>ceiling*.8):
            idx,q,a=rows.pop(0)
            lines=(session["summary"]+"\n"+short(q,40)+" → "+short(a,14)).strip().splitlines()
            session["summary"]=short("\n".join(lines[-6:]),260)
            session["last"]=idx
            messages=assemble()
    if cost(messages)>ceiling:
        raise ZAMError("⚠️ Превышен лимит контекста. Увеличь его через .zcontext.")
    return messages,before-len(rows)
