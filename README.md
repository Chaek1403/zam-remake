# Zetta AI Models (ZAM)

**Русский** · [English](README.en.md) · [Документация](https://chaek1403.github.io/zam-remake/) · [Архитектура](ARCHITECTURE.md)

ZAM — модуль для [Heroku Userbot](https://github.com/Heroku-userbot/Heroku), который позволяет управлять диалогами, ролями и документами в Telegram. Проект представляет собой переработанную версию [Zetta для Hikka](https://github.com/Chaek1403/Zetta-Hikka-AI) с отдельным ядром и адаптером Telegram.

> [!NOTE]
> **Версия 0.4.0 работает с локальным демонстрационным API.** Сервер имитирует ответы модели и вызывает инструменты. Чтение и экспорт файлов работают локально. Генерация текста, перевод и анализ содержимого пока недоступны.

## Возможности

- Раздельные истории диалогов по чатам и темам, поиск в SQLite и закреплённые факты.
- Подсчёт токенов и автоматическое сокращение истории до заданного размера контекста.
- Создание и импорт ролей в формате Markdown.
- Встроенные и пользовательские навыки с импортом `SKILL.md` из GitHub по SHA коммита.
- Извлечение текста из PDF, DOCX, DOC, TXT и MD, включая вложения в альбомах Telegram.
- Экспорт текста в PDF, DOCX и PPTX.
- Управление через команды и inline-меню владельца.

## Быстрый старт

### Установка в Telegram

Для установки нужны Linux, Python 3.10 и работающий Heroku Userbot. Установите зависимости и запустите локальный API по [инструкции](https://chaek1403.github.io/zam-remake/#install). Затем отправьте [ZAM.py](dist/ZAM.py) в «Избранное» и ответьте на файл командой `.lm`.

Проверьте загрузку модуля командой `.zam text`, а подключение к API — командой `.zmodel`.

### Консольное демо без Telegram

```sh
git clone https://github.com/Chaek1403/zam-remake.git
cd zam-remake
python3.10 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m adapters.console
```

Введите `.zai Привет` для проверки запроса и `.exit` для выхода. При первом запуске `tiktoken` может загрузить словарь.

## Основные команды

| Команда | Назначение |
| --- | --- |
| `.zam` | Открыть меню |
| `.zai <запрос>` | Отправить запрос или обработать вложения в сообщении, на которое дан ответ |
| `.znew <имя>` | Создать отдельный диалог |
| `.zrole <имя> <инструкция>` | Сохранить и активировать роль |
| `.zskill` | Показать доступные навыки |
| `.zexport pdf <текст>` | Создать документ из текста |
| `.help ZAM` | Показать справку модуля |

## Документация

- [Справочник команд](https://chaek1403.github.io/zam-remake/#commands)
- [Форматы файлов, ограничения и хранение данных](https://chaek1403.github.io/zam-remake/#files)
- [Создание и импорт навыков](https://chaek1403.github.io/zam-remake/#skills)
- [Структура проекта и обработка запросов](ARCHITECTURE.md)

<details>
<summary>Схема обработки вложений</summary>

![Обработка вложений в ZAM](assets/flow-ru.svg)

</details>

## Сборка и тестирование

Установите [системные зависимости для работы с документами](https://chaek1403.github.io/zam-remake/#install). Запустите сборку и тесты из корня проекта в активном виртуальном окружении.

```sh
python build.py
python -m unittest discover -s tests
```

Сборщик создаёт `dist/ZAM.py` из исходников в `zetta/`, `adapters/heroku/` и `builtin_skills/`.
