FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY outreach outreach
COPY templates templates
RUN mkdir -p logs data
ENTRYPOINT ["python", "-m", "outreach"]
CMD ["run", "--live"]
