FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends iputils-ping && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY meshmgr ./meshmgr
ENV BIND=0.0.0.0 PORT=8710 DB_PATH=/data/mesh.db PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8710
CMD ["python", "-m", "meshmgr", "serve"]
