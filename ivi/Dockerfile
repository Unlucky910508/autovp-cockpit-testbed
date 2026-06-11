FROM python:3.11-slim

WORKDIR /app

RUN pip install --no-cache-dir paho-mqtt

COPY ivi.py .

CMD ["python3", "-u", "ivi.py"]
