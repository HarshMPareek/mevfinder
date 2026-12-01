"""Every chain's data for the server (live SQLite stores when present, else saved reports), which chains a site shows,
and the per-visitor rate limit of the public site."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

from dotenv import load_dotenv

from arbkit.chain.settings import DEFAULT_CHAIN
from arbkit.chain.spec import ROOT, list_chains
from arbkit.site.jobs import JobManager
from arbkit.site.reports import ChainData

PUBLIC_RATE = (240, 60.0)  # API requests per window (seconds) per client address


def site_chains() -> list[str]:
    """The chains this site shows: every chain under chains/, or only the ones named in $ARB_SITE_CHAINS (comma
    separated, also read from .env) for a site that runs nodes for some of them. The others stay in the code; the site
    names them on its Other chains page with a link to the repository."""
    load_dotenv(ROOT / ".env", override=False)
    every = list_chains()
    wanted = [c.strip().lower() for c in os.environ.get("ARB_SITE_CHAINS", "").split(",") if c.strip()]
    unknown = [c for c in wanted if c not in every]
    if unknown:
        raise ValueError(
            f"ARB_SITE_CHAINS names unknown chain(s) {', '.join(unknown)}. Available: {', '.join(every)}."
        )
    return [c for c in every if c in wanted] if wanted else every


class RateLimiter:
    def __init__(self, limit: int, window: float):
        self.limit, self.window = limit, window
        self.hits: dict[str, list[float]] = {}
        self.lock = threading.Lock()

    MAX_CLIENTS = 50_000  # past this many tracked addresses, idle ones are dropped (memory stays bounded)

    def allow(self, client: str) -> bool:
        now = time.monotonic()
        with self.lock:
            if len(self.hits) > self.MAX_CLIENTS:
                self.hits = {k: v for k, v in self.hits.items() if v and now - v[-1] < self.window}
            recent = [t for t in self.hits.get(client, []) if now - t < self.window]
            if len(recent) >= self.limit:
                self.hits[client] = recent
                return False
            recent.append(now)
            self.hits[client] = recent
            return True


class Store:
    def __init__(self, reports_root: Path, public: bool = False, live_db: Path | None = None):
        self.reports_root = reports_root
        self.public = public
        self.live_db = live_db
        self.limiter = RateLimiter(*PUBLIC_RATE)
        self.chains = {name: self._chain(name) for name in site_chains()}
        # chains the code supports that this site does not show (ARB_SITE_CHAINS): named on /chains, never served
        self.code_only = [name for name in list_chains() if name not in self.chains]
        self.jobs = JobManager(reports_root if reports_root != ROOT / "reports" else None)
        # The chain a fresh browser opens on: the same one `./arb` uses when --chain is omitted.
        wanted = (os.environ.get("ARB_CHAIN") or DEFAULT_CHAIN, DEFAULT_CHAIN, *self.chains)
        self.default_chain = next((name for name in wanted if name in self.chains), None)

    def _chain(self, name: str) -> ChainData:
        """A chain with a live store (`--live-db DIR`, DIR/<chain>.sqlite) is served from it; others from reports."""
        if self.live_db and (self.live_db / f"{name}.sqlite").exists():
            from arbkit.site.live import LiveChainData

            return LiveChainData(name, self.live_db / f"{name}.sqlite")
        return ChainData(name, self.reports_root / name)

    def get(self, name: str) -> ChainData:
        if name not in self.chains:
            raise KeyError(name)
        chain = self.chains[name]
        if self.live_db and not hasattr(chain, "db_file") and (self.live_db / f"{name}.sqlite").exists():
            chain = self.chains[name] = self._chain(
                name
            )  # the follower created the store after the server started
        return chain
