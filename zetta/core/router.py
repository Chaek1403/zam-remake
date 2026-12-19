from zetta.providers.local import ZAMError


def route_for(routes, action):
    task = "chat" if action == "ask" else action
    if task not in routes:
        raise ZAMError("Задача не настроена. Проверь .zroute")
    return task, routes[task]
