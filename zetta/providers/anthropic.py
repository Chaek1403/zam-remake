import json


def anthropic_body(body):
    system=[]
    messages=[]
    for msg in body["messages"]:
        role=msg["role"]
        content=msg["content"]
        if role=="system":
            system.append(content)
            continue
        if role=="tool":
            role="user"
            content=[{"type":"tool_result","tool_use_id":msg["tool_call_id"],"content":content}]
        elif msg.get("tool_calls"):
            content=[{"type":"tool_use","id":call["id"],"name":call["function"]["name"],
                      "input":json.loads(call["function"]["arguments"])} for call in msg["tool_calls"]]
        messages.append({"role":role,"content":content})
    data={"model":body["model"],"max_tokens":4096,"messages":messages,"stream":True}
    if system:
        data["system"]="\n\n".join(system)
    if body.get("tools"):
        data["tools"]=[{"name":t["function"]["name"],"input_schema":t["function"]["parameters"]} for t in body["tools"]]
    return data
