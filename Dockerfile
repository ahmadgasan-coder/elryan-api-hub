FROM node:24.23.0-bookworm-slim@sha256:f3690d9da7fcdea20facb2f14f08cbd0f6e442164d8b4bae44f11e850597b48f AS web
WORKDIR /build
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.13.18-alpine3.24@sha256:9ef1a599f863231c3d91e941389bfdc4a2d6070557243d54df1a4e57015b960e
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 WEB_DIST=/app/web
WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN apk upgrade --no-cache && apk add --no-cache libgcc tzdata \
    && python -m pip install --no-cache-dir --require-hashes -r requirements.txt \
    && python -m pip uninstall -y pip
COPY backend/ ./
COPY --from=web /build/dist /app/web
RUN DJANGO_DEVELOPMENT=1 python manage.py collectstatic --noinput \
    && addgroup -g 10001 app && adduser -D -H -u 10001 -G app app
USER 10001:10001
EXPOSE 8000
CMD ["gunicorn", "--bind=0.0.0.0:8000", "--workers=2", "--threads=4", "--timeout=40", "config.wsgi:application"]
