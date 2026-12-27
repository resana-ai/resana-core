FROM pgsty/mc@sha256:6dbd022bd3c11bad8242646240b8fcd28f6facc1121b3616f6d0a49771f05080 AS tools
FROM alpine:3.23.8@sha256:469c9ea410b9215eaee7976ba6c0639039b444be8e5d638f7abbada189971eb2
COPY --from=tools /usr/bin/mc /usr/bin/mc
COPY --chmod=0555 deploy/production/storage/setup.sh /usr/local/bin/buckets
ENTRYPOINT ["/usr/local/bin/buckets"]
