# Облачные модели · 1.0.0

## Подключение

1. На KDE открой «ZAM — Ключи API» или запусти `python3 scripts/zam_keys.py` с установленным kdialog. Выбери сервис и введи ключ в локальном окне. Перезапуск не требуется. Утилита сохраняет ключ без проверки у провайдера.
2. В Избранном открой `.zam → Провайдеры → сервис → Добавить собственную модель`. В поле inline введи только ID модели из кабинета провайдера. Нажми результат, проверь название и выбери «Сохранить». Текстовая команда `.zam add deepseek deepseek-flash` сохраняет запись сразу. Сохранение не проверяет существование модели.
3. На главной странице .zam показаны постоянные номера до 20 моделей на аккаунт. В «Модели» выбери основную для текущего чата и темы. В «Задачи» отдельно назначь перевод, правку или код. Текстовые варианты — `.zmodel 1`, `.zroute translate 2`, `.zroute rewrite 2`.
4. Для одного запроса напиши `.zai --model 2 объясни этот текст`. Можно ответить на сообщение или документ. Разовый выбор модели не меняет настройки. Флаг `--once` дополнительно исключает локальную историю и факты, сохраняя роль, текущий запрос и вложения. Для обычного запроса выбранный API получит собранную историю, включая ответы других провайдеров. В reply передаются доступное имя автора, тип сообщения, текст, сведения о чате и инструкция. Документы читаются фрагментами по запросу инструмента.
5. Остановить текущую задачу в том же чате и теме можно через `.zstop` или `.stop`. Остановка закрывает поток, а шлюз Antigravity запрашивает отмену конкретной генерации. Провайдер может продолжить вычисление и начислить плату. Выполненные действия сохраняются.

## Незарегистрированные модели

Например, `.zai --model openrouter:автор/модель запрос`. Явный префикс задаёт маршрут. Иначе сначала ищется точное совпадение в каталоге. При совпадении нескольких записей нужен номер. Для новых имён предлагается сервис по префиксам gpt-, claude-, gemini-, deepseek-, qwen или по наличию / для OpenRouter. Неоднозначные прозвища требуют полного ID.

Перед вызовом незарегистрированной модели ZAM показывает маршрут и известные ставки либо предупреждает о неизвестной цене. Подтверждение `.zai --confirm КОД` действует пять минут в этой теме, один раз. Запись в каталоге не создаётся. Учитывай, что один запрос с инструментами может включать до 15 обращений. Ставки на 20 декабря 2026 взяты со страниц [OpenAI](https://developers.openai.com/api/docs/pricing), [Anthropic](https://platform.claude.com/docs/en/about-claude/pricing) и [DeepSeek](https://api-docs.deepseek.com/quick_start/pricing/). Это небольшой справочник, итоговая стоимость зависит от тарифа и использования.

## Ключи и протоколы

Для установки без KDE доступны переменные окружения процесса Heroku или локальный JSON `~/.config/zam/providers.json`. Файл содержит секреты открытым текстом, доступен только владельцу (0600). Не отправляй его через Telegram. Переменные имеют приоритет.

| Провайдер | Переменная | Поле JSON | Протокол |
| --- | --- | --- | --- |
| OpenAI | ZAM_OPENAI_KEY | openai | [Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) |
| Anthropic | ZAM_ANTHROPIC_KEY | anthropic | [Messages](https://platform.claude.com/docs/en/build-with-claude/streaming) |
| OpenRouter | ZAM_OPENROUTER_KEY | openrouter | [Chat Completions](https://openrouter.ai/docs/api/reference/overview) |
| DeepSeek | ZAM_DEEPSEEK_KEY | deepseek | [Chat Completions](https://api-docs.deepseek.com/) |
| Google | ZAM_GOOGLE_KEY | google | [Gemini OpenAI compatibility](https://ai.google.dev/gemini-api/docs/openai) |
| Qwen | ZAM_QWEN_KEY | qwen | [Alibaba Cloud](https://www.alibabacloud.com/help/en/model-studio/compatibility-of-openai-with-dashscope) |

Для Qwen добавь домен рабочего пространства в qwen_host или ZAM_QWEN_HOST, например WORKSPACE.ap-southeast-1.maas.aliyuncs.com с фактическим ID вместо WORKSPACE. Через OpenRouter нужен только ключ OpenRouter.

Прямые API должны поддерживать SSE и выбранную операцию. Для работы с документами и навыками нужно уметь вызывать функции по одной за шаг. У DeepSeek отключён режим thinking. Для прямых API итог редактирует команду. Автоматической смены провайдера и повторных вызовов после ошибки нет. Обновления Telegram появляются при получении новых фрагментов не чаще раза в пять секунд, финальный ответ сразу. Antigravity показывает только доступные частичные ответы без инструментов. Внешние чаты доступны только через Antigravity.

## English

Use the KDE key manager or set the environment variables above in the Heroku process. Keys in the optional local JSON file are plaintext and must be private (0600). Never enter secrets in Telegram. Add a model with .zam → Providers or .zam add PROVIDER MODEL. Use .zmodel 1, .zroute translate 2 or .zai --model 2 REQUEST. Model numbers are account-wide and routes are per chat and topic. A new model requires a one-use confirmation in the same topic within five minutes. History goes to the chosen service unless --once is set. A reply still sends the quoted text, author label and chat metadata. Each tool round may incur charges. SSE previews are throttled to five seconds. .zstop or .stop interrupts the local task. Billing may continue upstream. Cross-chat tools remain exclusive to Antigravity.
