FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends stress-ng \
    && rm -rf /var/lib/apt/lists/*

COPY passenger_entertainment.py .

CMD ["python3", "-u", "passenger_entertainment.py"]
