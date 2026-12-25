FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
# Optional extras, e.g. --build-arg EXTRAS="[yahoo]"
ARG EXTRAS=""
COPY pyproject.toml README.md ./
COPY backend ./backend
COPY frontend ./frontend
COPY .streamlit ./.streamlit
RUN pip install -e ".${EXTRAS}" && useradd --create-home app && mkdir /data && chown app /data
USER app
EXPOSE 8000 8501
CMD ["uvicorn", "backend.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
