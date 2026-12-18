"""Prepare a separate manifest directory for dedicated room service accounts."""

import argparse
from pathlib import Path

import yaml


def prepare(source: Path, output: Path, *, managers: set[str], readers: set[str]) -> None:
    """Keep the main product and browser credentials independent of interview access."""
    if managers & readers:
        raise ValueError("Choose one permission per product")
    documents = {path.name: yaml.safe_load(path.read_text()) for path in source.glob("*.yaml")}
    unknown = (managers | readers) - {doc["id"] for doc in documents.values()}
    if unknown:
        raise ValueError(f"Unknown products: {sorted(unknown)}")
    for doc in documents.values():
        product = doc["id"]
        if product not in managers | readers:
            continue
        permission = "write" if product in managers else "read"
        client_id = f"{product}-realtime"
        clients = doc.setdefault("oidc_clients", [])
        if any(item["client_id"] == client_id for item in clients):
            raise ValueError(f"Already configured: {client_id}")
        clients.append(
            {
                "client_id": client_id,
                "name": f"{product} realtime",
                "grant_types": ["client_credentials"],
                "scopes": ["platform", f"core.realtime:{permission}"],
            }
        )
    output.mkdir()
    for name, doc in documents.items():
        (output / name).write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--manager", action="append", default=[])
    parser.add_argument("--reader", action="append", default=[])
    args = parser.parse_args()
    prepare(args.source, args.output, managers=set(args.manager), readers=set(args.reader))
