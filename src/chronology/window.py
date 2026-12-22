"""Bounded acquisition adapter for local consumers using the shared evidence store.

The caller supplies decoded JSON pages over JSONL. Hashes therefore describe
canonical JSON, never the original HTTP bytes. The store is in memory only.
"""
import json
import os
import sys

from .collector import Store, canonical, digest, safe_root, scan


class PageCap(Exception):
    pass


class SourceUnavailable(Exception):
    pass


def send(value):
    print(canonical(value), flush=True)


def receive():
    line = sys.stdin.readline()
    if not line:
        raise SourceUnavailable()
    return json.loads(line)


class BridgeClient:
    def __init__(self, config):
        self.config = config
        self.checked_at = config["startedAt"]

    def pages(self, endpoint):
        config = self.config
        limit = config["maxPages"] if config["paginated"] else 1
        for number in range(1, limit + 1):
            path = endpoint
            if config["paginated"]:
                path += f"&per_page={config['pageSize']}&page={number}"
            send({"type": "read", "path": path})
            reply = receive()
            self.checked_at = reply["observedAt"]
            if not reply.get("ok"):
                raise SourceUnavailable()
            body = reply["body"]
            items = body[config["arrayKey"]] if config.get("arrayKey") else body
            if not isinstance(items, list) or (config["paginated"] and len(items) > config["pageSize"]):
                raise ValueError()
            raw = canonical(body).encode()
            yield path, raw, body
            if not config["paginated"]:
                return
            if len(items) < config["pageSize"]:
                return
        raise PageCap()


class WindowStore(Store):
    def __init__(self, client, root=None):
        super().__init__(root)
        self.client = client
        self.evidence = []

    def page(self, run, repo, source, raw, items, kind, observed=None):
        observed = self.client.checked_at
        super().page(run, repo, source, raw, items, kind, observed)
        self.evidence.append({"source": source, "sha256": digest(raw),
                              "encoding": "canonical-json-v1", "observedAt": observed,
                              "items": items})


def main():
    os.umask(0o077)
    config = receive()
    if not (1 <= config["pageSize"] <= 100 and 1 <= config["maxPages"] <= 10):
        raise ValueError("Invalid bounds")
    client = BridgeClient(config)
    corpus = os.environ.get("TALARIA_CHRONOLOGY_CORPUS")
    if corpus and (not os.path.isabs(corpus) or not isinstance(config.get("repoId"), int) or config["repoId"] < 1):
        raise ValueError("Private corpus requires an absolute path and repository identity")
    root = safe_root(corpus) if corpus else None
    store = WindowStore(client, root)
    try:
        run = store.run({"method": "consumer-window-v1", "repositoryId": config.get("repoId"),
                         "encoding": "canonical-json-v1", "source": config["path"],
                         "paginated": config["paginated"], "pageSize": config["pageSize"],
                         "maxPages": config["maxPages"] if config["paginated"] else 1})
        scan(store, client, run, config.get("repoId") or 0, config["path"], config["key"], config.get("arrayKey"))
        status, _, _, error = store.db.execute("SELECT status,pages,items,error FROM coverage").fetchone()
        coverage = ("capped" if error == "PageCap" else "interrupted" if status == "partial"
                    else "unavailable" if status == "failed" else "traversed" if config["paginated"] else "bounded")
        send({"type": "result", "coverage": coverage, "storage": "private_corpus" if root else "memory",
              "checkedAt": client.checked_at,
              "pages": store.evidence})
    finally:
        store.close()


if __name__ == "__main__":
    main()
