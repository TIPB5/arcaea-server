FROM python:3.12-slim

WORKDIR /srv/arcaea

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY web ./web

ENV ARCAEA_DATA=/data \
    ARCAEA_DB=sqlite:////data/arcaea.db \
    ARCAEA_SONGS=/data/songs

VOLUME ["/data"]
EXPOSE 8080

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
