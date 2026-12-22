FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .
COPY config.yaml seed.yaml ./
VOLUME ["/app/data"]
EXPOSE 8445
CMD ["piwebapi-sim", "--host", "0.0.0.0", "--port", "8445"]
