FROM python:3.13-slim
WORKDIR /app
COPY . /app
ENV PYTHONUNBUFFERED=1
RUN useradd -m -u 10001 app && mkdir -p /app/.tunelock && chown -R app:app /app
USER app
EXPOSE 8765
CMD ["python", "run.py", "serve", "--host", "0.0.0.0", "--port", "8765"]
