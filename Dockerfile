FROM python:3.11-slim

# Install kubectl
RUN apt-get update && apt-get install -y curl && \
    curl -LO "https://dl.k8s.io/release/$(curl -L -s https://dl.k8s.io/release/stable.txt)/bin/linux/amd64/kubectl" && \
    install -o root -g root -m 0755 kubectl /usr/local/bin/kubectl && \
    rm kubectl && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY agent/ ./agent/
COPY rag/ ./rag/
COPY slack_bot/ ./slack_bot/
COPY runbooks/ ./runbooks/

# Create __init__ files
RUN touch agent/__init__.py rag/__init__.py slack_bot/__init__.py

# Non-root user for security
RUN useradd -m -u 1000 sre && chown -R sre:sre /app
USER sre

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "agent.main:app", "--host", "0.0.0.0", "--port", "8000"]

