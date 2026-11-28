"""Small client for the Socrata API that data.seattle.gov runs on."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator, Sequence

import requests

from . import config

RETRY_STATUS = {429, 500, 502, 503, 504}


class SocrataError(RuntimeError):
    pass


class SocrataClient:
    def __init__(
        self,
        session: requests.Session | None = None,
        app_token: str | None = None,
        page_size: int = config.PAGE_SIZE,
        timeout: float = 180,
        max_retries: int = 4,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.session = session or requests.Session()
        self.page_size = page_size
        self.timeout = timeout
        self.max_retries = max_retries
        self.sleep = sleep
        self.headers = {"Accept": "application/json"}
        if app_token:
            self.headers["X-App-Token"] = app_token

    def dataset_updated_at(self) -> int:
        """Unix time of the city's last data update. The whole dataset is replaced about once a day."""
        meta = self._get_json(config.METADATA_URL, params=None)
        return int(meta["rowsUpdatedAt"])

    def fetch(self, where: str, columns: Sequence[str]) -> Iterator[list[dict]]:
        """Yield pages of rows matching a SoQL `where` clause, ordered by offense_id."""
        offset = 0
        while True:
            params = {
                "$select": ",".join(columns),
                "$where": where,
                "$order": "offense_id",
                "$limit": self.page_size,
                "$offset": offset,
            }
            page = self._get_json(config.RESOURCE_URL, params)
            if not isinstance(page, list):
                raise SocrataError(f"Unexpected response: {str(page)[:200]}")
            if page:
                yield page
            if len(page) < self.page_size:
                return
            offset += self.page_size

    def _get_json(self, url: str, params: dict | None):
        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                response = self.session.get(url, params=params, headers=self.headers, timeout=self.timeout)
            except requests.ConnectionError as error:
                last_error = error
            else:
                if response.status_code == 200:
                    return response.json()
                if response.status_code not in RETRY_STATUS:
                    raise SocrataError(f"HTTP {response.status_code}: {response.text[:300]}")
                last_error = SocrataError(f"HTTP {response.status_code}")
            if attempt < self.max_retries:
                self.sleep(2**attempt)
        raise SocrataError(f"Gave up after {self.max_retries + 1} tries: {last_error}")
