FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY fpl_client.py state.py bot.py remind_once.py ./

CMD ["python", "bot.py"]
