FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir .
COPY config.yaml ./
EXPOSE 8443
CMD ["aim-sim", "--host", "0.0.0.0", "--port", "8443"]
