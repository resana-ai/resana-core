FROM python:3.13.18-alpine@sha256:2dafa4c95926379dcc636436837cce19e084c7c42cf65f141e011529febca06e
COPY --chmod=0444 deploy/production/monitor/probes.py /probes.py
USER 65534:65534
ENTRYPOINT ["python", "-B", "/probes.py"]
