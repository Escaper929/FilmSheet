FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    fonts-noto-cjk fonts-noto-cjk-extra \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY api/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY api/main.py .
COPY api/index.html .
COPY api/manifest.json .
COPY api/sw.js .
COPY api/icon-192.png .
COPY api/icon-512.png .
COPY assets/pack-images/catalog.json ./assets/pack-images/catalog.json
COPY assets/pack-images/胶卷铭牌EINKY.zip ./assets/pack-images/
COPY assets/pack-images/photos/ ./assets/pack-images/photos/
COPY processor/ ./processor/
COPY engine/ ./engine/
COPY utils/ ./utils/
COPY filmsheet/ ./filmsheet/

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
