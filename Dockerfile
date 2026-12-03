FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=America/Sao_Paulo ESTADO_DIR=/dados/estado

# Fuso de Brasília: o agente usa a hora local para saber se o prazo de resposta venceu
RUN apt-get update && apt-get install -y --no-install-recommends tzdata && rm -rf /var/lib/apt/lists/*

WORKDIR /srv
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY *.py ./
COPY app ./app

# Usuário sem privilégios; /dados é a única pasta em que ele escreve
RUN useradd --system --uid 10001 agente && mkdir -p /dados && chown agente /dados
USER agente

EXPOSE 8001
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/', timeout=4)"

# 1 worker: as travas de gravação e de rodada valem dentro de um único processo
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001", "--workers", "1"]