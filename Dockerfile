FROM python:3.10-slim
WORKDIR /opt/zetta
RUN apt-get update && apt-get install -y --no-install-recommends antiword poppler-utils fontconfig fonts-dejavu-core && rm -rf /var/lib/apt/lists/* && useradd --create-home zetta
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY zetta/ zetta/
COPY builtin_skills/ builtin_skills/
COPY adapters/__init__.py adapters/console.py adapters/
COPY tests/test_server.py tests/test_server.py
COPY server.py zam_gateway.py GEMINI.md build.py ./
USER zetta
RUN python -c "import tiktoken; tiktoken.get_encoding('o200k_base')"
CMD ["python", "-B", "-m", "adapters.console"]
