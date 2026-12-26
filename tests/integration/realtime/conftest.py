"""A real realtime stack for integration tests: Postgres and Mailpit in testcontainers, a real
livekit-server, and Resana Core's own `serve` and `worker` processes wired to them.

Every credential is generated for the run; LiveKit sends its webhooks to the Core process.
Images can be overridden with `MIRROR`, `REALTIME_POSTGRES_IMAGE`, `REALTIME_MAILPIT_IMAGE` and
`REALTIME_LIVEKIT_IMAGE`.
"""

import os
import re
import secrets
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
import yaml
from testcontainers.community.postgres import PostgresContainer
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import LogMessageWaitStrategy

from resana_core.realtime.clients import prepare

ROOT = Path(__file__).resolve().parents[3]
MIRROR = os.environ.get("MIRROR", "mirror.gcr.io")
POSTGRES_IMAGE = os.environ.get("REALTIME_POSTGRES_IMAGE", f"{MIRROR}/library/postgres:18-alpine")
MAILPIT_IMAGE = os.environ.get("REALTIME_MAILPIT_IMAGE", f"{MIRROR}/axllent/mailpit:v1.31")
LIVEKIT_IMAGE = os.environ.get(
    "REALTIME_LIVEKIT_IMAGE", f"{MIRROR}/livekit/livekit-server:v1.13.11"
)


def free_port(kind: int = socket.SOCK_STREAM) -> int:
    with socket.socket(socket.AF_INET, kind) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@dataclass(frozen=True, slots=True)
class LiveKit:
    http_url: str
    ws_url: str
    api_key: str
    api_secret: str


@dataclass(frozen=True, slots=True)
class Mailpit:
    smtp_host: str
    smtp_port: int
    api: str

    def code_for(self, email: str, *, timeout: float = 30) -> str:
        """The six-digit code Core mailed to `email` (newest message)."""
        deadline = time.monotonic() + timeout
        with httpx.Client(base_url=self.api, timeout=10) as client:
            while time.monotonic() < deadline:
                found = client.get("/api/v1/search", params={"query": f'to:"{email}"'}).json()
                for message in found.get("messages") or []:
                    body = client.get(f"/api/v1/message/{message['ID']}").json()
                    match = re.search(r"\b(\d{6})\b", body.get("Text") or "")
                    if match:
                        return match.group(1)
                time.sleep(0.5)
        raise TimeoutError(f"no code mailed to {email}")


@dataclass(frozen=True, slots=True)
class Core:
    url: str
    database_url: str
    env: dict[str, str]
    client_id: str
    client_secret: str


@pytest.fixture(scope="session")
def postgres() -> Iterator[str]:
    if os.environ.get("CORE_TEST_POSTGRES"):
        yield os.environ["CORE_TEST_POSTGRES"]
        return
    with PostgresContainer(POSTGRES_IMAGE, driver="asyncpg") as pg:
        yield pg.get_connection_url()


@pytest.fixture(scope="session")
def mailpit() -> Iterator[Mailpit]:
    if os.environ.get("CORE_TEST_POSTGRES"):
        yield Mailpit(
            "127.0.0.1",
            int(os.getenv("CORE_TEST_SMTP_PORT", "1025")),
            os.getenv("CORE_TEST_MAILPIT", "http://127.0.0.1:8025"),
        )
        return
    container = (
        DockerContainer(MAILPIT_IMAGE)
        .with_exposed_ports(1025, 8025)
        .waiting_for(LogMessageWaitStrategy("accessible via"))
    )
    with container:
        host = container.get_container_host_ip()
        yield Mailpit(
            smtp_host=host,
            smtp_port=int(container.get_exposed_port(1025)),
            api=f"http://{host}:{container.get_exposed_port(8025)}",
        )


@pytest.fixture(scope="session")
def core_port() -> int:
    return free_port()


@pytest.fixture(scope="session")
def livekit(core_port: int) -> Iterator[LiveKit]:
    """livekit-server on the host network so it reaches Core on 127.0.0.1 and clients reach its
    ICE candidates on loopback."""
    http_port, tcp_port, udp_port = free_port(), free_port(), free_port(socket.SOCK_DGRAM)
    key, secret = "rt" + secrets.token_hex(6), secrets.token_urlsafe(32)
    config = {
        "port": http_port,
        "bind_addresses": ["127.0.0.1"],
        "rtc": {
            "tcp_port": tcp_port,
            "udp_port": udp_port,
            "use_external_ip": False,
            "node_ip": "127.0.0.1",
        },
        "keys": {key: secret},
        "webhook": {
            "api_key": key,
            "urls": [f"http://127.0.0.1:{core_port}/platform/v1/realtime/livekit/webhook"],
        },
        "logging": {"level": "info"},
    }
    binary = os.getenv("CORE_TEST_LIVEKIT_BINARY")
    if binary:
        with subprocess.Popen(  # noqa: S603 - explicit test environment server
            [binary], env={**os.environ, "LIVEKIT_CONFIG": yaml.safe_dump(config)}
        ) as proc:
            base = f"http://127.0.0.1:{http_port}"
            try:
                _wait_http(base + "/", timeout=25, proc=proc)
                yield LiveKit(
                    http_url=base,
                    ws_url=f"ws://127.0.0.1:{http_port}",
                    api_key=key,
                    api_secret=secret,
                )
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
        return
    container = (
        DockerContainer(LIVEKIT_IMAGE)
        .with_kwargs(network_mode="host")
        .with_env("LIVEKIT_CONFIG", yaml.safe_dump(config))
        .waiting_for(LogMessageWaitStrategy("starting LiveKit server"))
    )
    with container:
        yield LiveKit(
            http_url=f"http://127.0.0.1:{http_port}",
            ws_url=f"ws://127.0.0.1:{http_port}",
            api_key=key,
            api_secret=secret,
        )
        sys.stderr.write(_tail(container.get_logs(), "livekit"))


def _tail(logs: tuple[bytes, bytes], name: str, lines: int = 40) -> str:
    text = (logs[0] + logs[1]).decode(errors="replace").splitlines()[-lines:]
    return f"\n----- {name} (last {lines} lines)\n" + "\n".join(text) + "\n"


def _wait_http(url: str, *, timeout: float, proc: subprocess.Popen[bytes]) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"{proc.args} exited with {proc.returncode}")
        try:
            if httpx.get(url, timeout=2).status_code < 500:
                return
        except httpx.TransportError:
            pass
        time.sleep(0.3)
    raise TimeoutError(url)


@pytest.fixture(scope="session")
def core(
    postgres: str,
    mailpit: Mailpit,
    livekit: LiveKit,
    core_port: int,
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[Core]:
    """Core's real `migrate`, `serve` and `worker` commands against the containers."""
    logs = tmp_path_factory.mktemp("core-logs")
    manifests = logs / "manifests"
    prepare(ROOT / "deploy" / "products", manifests, managers={"fori"}, readers={"kadr"})
    client_secret = secrets.token_urlsafe(32)
    url = f"http://127.0.0.1:{core_port}"
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("CORE_")},
        "CORE_ENV": "test",
        "CORE_SECRET_KEY": secrets.token_urlsafe(48),
        "CORE_CONTACT_HASH_KEY": secrets.token_urlsafe(32),
        "CORE_DATABASE_URL": postgres,
        "CORE_ISSUER": url,
        "CORE_PUBLIC_URL": url,
        "CORE_SMTP_HOST": mailpit.smtp_host,
        "CORE_SMTP_PORT": str(mailpit.smtp_port),
        "CORE_SMTP_STARTTLS": "false",
        "CORE_CLIENT_SECRET_FORI_REALTIME": client_secret,
        "CORE_CLIENT_SECRET_KADR_REALTIME": secrets.token_urlsafe(32),
        "CORE_PRODUCT_MANIFESTS": str(manifests),
        "CORE_REALTIME__LIVEKIT_URL": livekit.http_url,
        "CORE_REALTIME__LIVEKIT_API_KEY": livekit.api_key,
        "CORE_REALTIME__LIVEKIT_API_SECRET": livekit.api_secret,
        "CORE_REALTIME__REAPER_INTERVAL_SECONDS": "1",
        "CORE_REALTIME__END_GRACE_SECONDS": "0",
        "CORE_REALTIME__MIN_DURATION_SECONDS": "5",
        "CORE_REALTIME__JOIN_URL_TEMPLATE": "https://join.example.test/r/{code}",
        "CORE_LOG_JSON": "false",
    }
    python = sys.executable
    subprocess.run(  # noqa: S603 - our own interpreter and CLI
        [python, "-m", "resana_core", "migrate"], env=env, cwd=ROOT, check=True
    )
    procs: list[subprocess.Popen[bytes]] = []
    worker_port = free_port()
    try:
        serve_log = (logs / "serve.log").open("wb")
        worker_log = (logs / "worker.log").open("wb")
        server = subprocess.Popen(  # noqa: S603
            [python, "-m", "resana_core", "serve", "--host", "127.0.0.1", "--port", str(core_port)],
            env=env,
            cwd=ROOT,
            stdout=serve_log,
            stderr=subprocess.STDOUT,
        )
        procs.append(server)
        worker = subprocess.Popen(  # noqa: S603
            [
                python,
                "-m",
                "resana_core",
                "worker",
                "--port",
                str(worker_port),
                "--no-inbound-smtp",
            ],
            env=env,
            cwd=ROOT,
            stdout=worker_log,
            stderr=subprocess.STDOUT,
        )
        procs.append(worker)
        _wait_http(f"{url}/healthz", timeout=60, proc=server)
        _wait_http(f"http://127.0.0.1:{worker_port}/livez", timeout=60, proc=worker)
        yield Core(
            url=url,
            database_url=postgres,
            env=env,
            client_id="fori-realtime",
            client_secret=client_secret,
        )
    finally:
        for proc in procs:
            proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
        for name in ("serve.log", "worker.log"):
            path = logs / name
            if path.exists():
                text = path.read_text(errors="replace").splitlines()[-60:]
                sys.stderr.write(f"\n----- core {name}\n" + "\n".join(text) + "\n")
