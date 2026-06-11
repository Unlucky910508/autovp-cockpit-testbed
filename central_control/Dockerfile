FROM python:3.11-slim

WORKDIR /app

RUN pip install --no-cache-dir paho-mqtt

COPY central_control.py .

CMD ["python3", "-u", "central_control.py"]
