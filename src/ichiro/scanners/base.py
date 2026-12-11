import time
from typing import Protocol

import requests

from ichiro.scanners.privacy import redact_addresses

USER_AGENT = "ichiro-research/0.1"


class ScannerError(RuntimeError):
    pass


class ScannerClient:
    def __init__(self, session=None, timeout=20, tries=4, backoff=1.0):
        self.session = session or requests.Session()
        self.session.headers.setdefault("User-Agent", USER_AGENT)
        self.timeout = timeout
        self.tries = tries
        self.backoff = backoff

    def _request(self, method, url, *, params=None, json_body=None, secrets=()):
        last_exc = None
        for attempt in range(self.tries):
            try:
                if method == "GET":
                    r = self.session.get(url, params=params, timeout=self.timeout)
                elif method == "POST":
                    r = self.session.post(url, json=json_body, timeout=self.timeout)
                else:
                    raise ScannerError(f"unsupported read-only method: {method}")
                if r.status_code == 429 or r.status_code >= 500:
                    last_exc = ScannerError(f"HTTP {r.status_code} from {redact_addresses(url, secrets)}")
                    if attempt + 1 < self.tries:
                        time.sleep(self.backoff * (2 ** attempt))
                        continue
                    raise last_exc
                r.raise_for_status()
                return r.json()
            except ScannerError:
                raise
            except (requests.Timeout, requests.ConnectionError) as exc:
                last_exc = ScannerError(redact_addresses(str(exc), secrets))
                if attempt + 1 < self.tries:
                    time.sleep(self.backoff * (2 ** attempt))
                    continue
                raise last_exc from None
            except requests.RequestException as exc:
                msg = redact_addresses(str(exc), secrets)
                raise ScannerError(msg) from None
            except ValueError as exc:
                msg = redact_addresses(str(exc), secrets)
                raise ScannerError(msg) from None
        raise last_exc or ScannerError("request failed")

    def get_json(self, url, *, params=None, secrets=()):
        return self._request("GET", url, params=params, secrets=secrets)

    def post_json(self, url, *, json_body=None, secrets=()):
        return self._request("POST", url, json_body=json_body, secrets=secrets)


class TraderScanner(Protocol):
    source: str

    def collect(self, traders, *, recv_ts=None) -> dict[str, list[dict]]:
        ...
