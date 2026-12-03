# Una sola imagen para todos los microservicios del lab; la variable SERVICE elige cuál arranca.
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
# opentelemetry-bootstrap detecta las librerías instaladas (fastapi, httpx, psycopg, kafka...) e instala su instrumentación.
RUN pip install --no-cache-dir -r requirements.txt && opentelemetry-bootstrap -a install
COPY . .
# opentelemetry-instrument = auto-instrumentación: trazas de HTTP, SQL y Kafka sin tocar el código del servicio.
# exec: la app reemplaza al shell y recibe la señal de apagado (sin exec, Kubernetes espera 30 s y la mata a la fuerza).
CMD ["sh", "-c", "exec opentelemetry-instrument uvicorn ${SERVICE}.main:app --host 0.0.0.0 --port 8000"]
