# One image: the API, the built frontend and the migrations.
#
#   docker build -t email-automation .
#   docker run --env-file <file> email-automation alembic upgrade head   # migrate
#   docker run --env-file <file> -p 8080:8080 email-automation           # serve
#
# Migrations are never run by the app itself. The base images are pinned by
# digest; update the tag and digest together.

FROM node:22.24.0-bookworm-slim@sha256:c88745c2d38bc82ba20d2bdfdb18423b1d2b8968dbcfc6dbae140044ed14b31e AS frontend
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
# No VITE_API_URL: the frontend calls the origin that serves it.
RUN npm run build

FROM python:3.11.18-slim-bookworm@sha256:239247b4474bd06f64928957080b8b3f0e6b889288c1d1c9cbe77ad489628254
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv
COPY backend/requirements.txt ./
RUN pip install -r requirements.txt
COPY backend/alembic.ini ./
COPY backend/alembic ./alembic
COPY backend/app ./app
COPY --from=frontend /src/dist ./static
# Compiled here because the app's user cannot write next to the sources.
RUN python -m compileall -q app alembic \
    && useradd --system --uid 10001 --no-create-home app \
    && mkdir local-storage \
    && chown app local-storage
USER 10001
ENV PORT=8080
EXPOSE 8080
# Exec form, so the server itself gets SIGTERM and can finish what it is doing.
CMD ["python", "-m", "app.serve"]
