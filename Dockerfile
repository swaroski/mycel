FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web ./
RUN npm run build

FROM rust:1.89-slim-trixie AS server
WORKDIR /src
COPY Cargo.toml Cargo.lock ./
COPY crates crates
RUN cargo build --release --locked -p mycel-server

FROM debian:trixie-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends bubblewrap ca-certificates chromium python3 python3-venv tesseract-ocr \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 1000 mycel \
 && install -d -o mycel /data
COPY python /tmp/python
RUN python3 -m venv /opt/mycel && /opt/mycel/bin/pip install --no-cache-dir '/tmp/python[all]' && rm -r /tmp/python
COPY --from=server /src/target/release/mycel-server /usr/local/bin/
COPY --from=web /web/dist /srv/web
COPY LICENSE THIRD-PARTY.md THIRD-PARTY-LICENSES.txt /usr/share/doc/mycel/
USER mycel
WORKDIR /data
VOLUME /data
ENV MYCEL_ADDR=0.0.0.0:4000 MYCEL_DB=/data/mycel.db MYCEL_WEB_DIR=/srv/web MYCEL_PYTHON=/opt/mycel/bin/python
EXPOSE 4000
CMD ["mycel-server"]
