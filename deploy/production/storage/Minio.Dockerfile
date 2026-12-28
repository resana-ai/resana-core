FROM pgsty/minio:RELEASE.2026-08-04T00-00-00Z@sha256:b6bfe7239bfc83fb90d31612d9704d86039dd714f7904b3f1ad68f211e602372 AS binaries
# The publisher's base system requires x86-64-v2. The server itself is static GOAMD64=v1.
FROM alpine:3.23.8@sha256:469c9ea410b9215eaee7976ba6c0639039b444be8e5d638f7abbada189971eb2
COPY --from=binaries /usr/bin/minio /usr/bin/minio
RUN mkdir -p /data /home/storage && chown 10001:10001 /data /home/storage
USER 10001:10001
ENV HOME=/home/storage
ENTRYPOINT ["/usr/bin/minio"]
