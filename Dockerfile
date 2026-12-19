FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/dados FRONTEND_DIR=/app/frontend
WORKDIR /app
# o rasterio precisa da libexpat, que não vem na imagem slim
RUN apt-get update && apt-get install -y --no-install-recommends libexpat1 && rm -rf /var/lib/apt/lists/*
# laudo em PDF (WeasyPrint): Pango e a fonte IBM Plex. Se algum pacote faltar, a imagem sai assim mesmo
# (o botão de PDF avisa e o relatório continua imprimindo pelo navegador)
RUN apt-get update && (apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-ibm-plex fonts-dejavu-core \
      || apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 fonts-dejavu-core || true) && rm -rf /var/lib/apt/lists/*
# Liberation Sans: mesmas medidas da Arial, para os gráficos e mapas do laudo em Word saírem na mesma fonte do texto
RUN apt-get update && (apt-get install -y --no-install-recommends fonts-liberation || true) && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt
COPY backend /app/backend
COPY frontend /app/frontend
WORKDIR /app/backend
VOLUME ["/dados"]
EXPOSE 8000
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
