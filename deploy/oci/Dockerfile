# Package already built, independently verified native and browser artifacts.
# Do not compile the product or rebuild the browser here.
FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979 AS providers
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv ca-certificates && rm -rf /var/lib/apt/lists/*
COPY providers/ /work/providers/
COPY locks/ /work/locks/
COPY verify-locks.py /work/verify-locks.py
RUN set -eu; for p in google mcp s3; do \
    python3 /work/verify-locks.py "/work/providers/$p/requirements.txt" "/work/locks/$p.txt"; \
    dir="/opt/board/providers/$p"; mkdir -p "$dir"; \
    python3 -m venv --copies "$dir/venv"; \
    "$dir/venv/bin/python" -m pip --disable-pip-version-check install --no-deps --only-binary=:all: --require-hashes --no-compile -r "/work/locks/$p.txt"; \
    "$dir/venv/bin/python" -m pip check; \
    if [ -L "$dir/venv/lib64" ]; then rm "$dir/venv/lib64"; fi; \
    cp "/work/providers/$p/helper.py" "$dir/helper.py"; chmod 0644 "$dir/helper.py"; \
    if [ "$p" = mcp ]; then cp /work/providers/mcp/authorization.py "$dir/authorization.py"; chmod 0644 "$dir/authorization.py"; fi; \
    find "$dir" -name __pycache__ -type d -prune -exec rm -rf {} +; \
    test -z "$(find "$dir" -type l -print -quit)"; \
    count=$(find "$dir" -mindepth 1 | wc -l); test "$count" -le 8192; \
    chmod -R a+rX,go-w "$dir"; \
  done
RUN /opt/board/providers/google/venv/bin/python -I -B -c 'import authlib, joserfc, requests, cryptography' && \
    /opt/board/providers/mcp/venv/bin/python -I -B -c 'import sys; sys.path.insert(0,"/opt/board/providers/mcp"); import authorization,authlib,joserfc,cryptography' && \
    /opt/board/providers/s3/venv/bin/python -I -B -c 'import boto3,botocore'

FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979 AS core
ARG SOURCE_SHA
ARG PLASMA_SHA256
ARG LIBPQ_SHA256
ARG LIBPQ_VERSION
LABEL org.opencontainers.image.title="Plasma" org.opencontainers.image.revision=$SOURCE_SHA org.opencontainers.image.source="https://github.com/ogdakke/plasma" io.plasma.native.sha256=$PLASMA_SHA256 io.plasma.libpq.sha256=$LIBPQ_SHA256
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl libcurl4t64 python3 libpq5 libssl3t64 libzstd1 zlib1g passwd && rm -rf /var/lib/apt/lists/* && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' libpq5)" ge 17
COPY plasma /usr/local/bin/plasma
COPY libpq.so.5 /opt/board/lib/libpq.so.5
COPY --from=providers /opt/board/providers /opt/board/providers
COPY plasma-entrypoint.sh /usr/local/bin/plasma-entrypoint
COPY verify-runtime.py /opt/board/build-evidence/verify-runtime.py
ENV LD_LIBRARY_PATH=/opt/board/lib PYTHONDONTWRITEBYTECODE=1
RUN set -eu; printf '%s' "$SOURCE_SHA" | grep -Eq '^[0-9a-f]{40}$'; \
    test "$(sha256sum /usr/local/bin/plasma | cut -d ' ' -f1)" = "$PLASMA_SHA256"; \
    test "$(sha256sum /opt/board/lib/libpq.so.5 | cut -d ' ' -f1)" = "$LIBPQ_SHA256"; \
    ldd /usr/local/bin/plasma | grep -F '/opt/board/lib/libpq.so.5'; \
    ! ldd /usr/local/bin/plasma | grep -q 'not found'; \
    chown -R root:root /opt/board /usr/local/bin/plasma /usr/local/bin/plasma-entrypoint; \
    chmod -R a+rX,go-w /opt/board; chmod 755 /usr/local/bin/plasma /usr/local/bin/plasma-entrypoint; \
    chmod 0644 /opt/board/lib/libpq.so.5; \
    groupadd --system --gid 10001 plasma; \
    useradd --system --uid 10001 --gid 10001 --home-dir /var/lib/plasma --shell /usr/sbin/nologin plasma; \
    install -d -o 10001 -g 10001 -m 0700 /var/lib/plasma; \
    printf '%s\n' "$SOURCE_SHA" > /opt/board/build-evidence/source-sha; \
    dpkg-query -W > /opt/board/build-evidence/runtime-packages.txt; \
    chmod 0644 /opt/board/build-evidence/source-sha /opt/board/build-evidence/runtime-packages.txt
USER 10001:10001
RUN python3 -I -B /opt/board/build-evidence/verify-runtime.py "$PLASMA_SHA256" "$LIBPQ_SHA256" "$LIBPQ_VERSION"
WORKDIR /var/lib/plasma
EXPOSE 8080
ENTRYPOINT ["/usr/local/bin/plasma-entrypoint"]
CMD ["serve"]

FROM core AS with-web
ARG PLASMA_SHA256
ARG LIBPQ_SHA256
ARG LIBPQ_VERSION
ARG WEB_TREE_SHA256
LABEL io.plasma.web.tree-sha256=$WEB_TREE_SHA256
ENV BOARD_WEB_ROOT=/opt/board/web
USER root
COPY web/ /opt/board/web/
RUN set -eu; test -z "$(find /opt/board/web ! -type f ! -type d -print -quit)"; \
    chown -R root:root /opt/board/web; \
    find /opt/board/web -type d -exec chmod 0755 {} +; \
    find /opt/board/web -type f -exec chmod 0644 {} +
USER 10001:10001
RUN python3 -I -B /opt/board/build-evidence/verify-runtime.py "$PLASMA_SHA256" "$LIBPQ_SHA256" "$LIBPQ_VERSION" "$WEB_TREE_SHA256"

FROM core AS default
