FROM python:3.11-slim

WORKDIR /app

RUN pip install --no-cache-dir paho-mqtt

COPY mcu_service.py .

CMD ["python3", "-u", "mcu_service.py"]
