FROM python:3.13-slim
WORKDIR /app
COPY solution.py /app/solution.py
EXPOSE 8765
CMD ["sh", "-c", "python solution.py --host 0.0.0.0 --port ${PORT:-8765}"]
