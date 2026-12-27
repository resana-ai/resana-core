FROM haproxy:3.2-alpine@sha256:b0277d2d1dd31051fc74fe5f81b3ed1c9df10046b43a5ec3cf7eb3ce1e7a7d62
COPY --chmod=0444 deploy/production/search/haproxy.cfg /usr/local/etc/haproxy/haproxy.cfg
COPY --chmod=0555 deploy/production/search/start.sh /usr/local/bin/start-search
USER haproxy
ENTRYPOINT ["/usr/local/bin/start-search"]
