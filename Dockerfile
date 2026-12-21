FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Read-only by construction: mount incident bundles read-only, e.g.
#   docker run --rm -v "$PWD/incidents:/app/incidents:ro" -v "$PWD/out:/app/out" -e ANTHROPIC_API_KEY sentinel
ENTRYPOINT ["python", "-m", "sentinel"]
CMD ["run-all", "--incidents", "incidents", "--out", "out"]
