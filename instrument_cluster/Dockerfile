FROM python:3.11-slim

WORKDIR /app

RUN pip install --no-cache-dir paho-mqtt

RUN mkdir -p /logs

COPY ic.py .

CMD ["python3", "-u", "ic.py"]
