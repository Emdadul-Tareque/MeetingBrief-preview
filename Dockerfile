FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py tasks_oauth.py tasks-bridge.js share-viewer.html viewer.css viewer.js follow-ups.js google-tasks.js logo.png NotoSerifBengali-Bold.ttf LICENSE-Noto.txt ./
USER 65534
EXPOSE 8080
CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--workers", "1", "--threads", "4", "app:application"]
