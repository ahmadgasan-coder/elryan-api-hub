FROM postgres:18.7-alpine3.24@sha256:0115267ab5a509022df9319c77be365cef335adb71556c75f60f5360ee247e71
# The upstream entrypoint uses gosu only to drop from root to postgres.
RUN apk upgrade --no-cache && apk add --no-cache su-exec \
    && sed -i 's/exec gosu postgres /exec su-exec postgres /' /usr/local/bin/docker-entrypoint.sh \
    && grep -q 'exec su-exec postgres ' /usr/local/bin/docker-entrypoint.sh \
    && rm /usr/local/bin/gosu
