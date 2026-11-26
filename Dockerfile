FROM python:3.15-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Reads WORDBOMB_TOKEN, WORDBOMB_DB_PASS and WORDBOMB_DB_HOST from the environment.
# The vote webhook listens on port 8066 when WEBHOOK_VERIFY is set.
EXPOSE 8066
CMD ["python", "bot.py"]
