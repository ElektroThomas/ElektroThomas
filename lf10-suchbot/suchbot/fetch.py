"""HTTP-Abruf: höflich (robots.txt, Pausen pro Host), mit Erkennung von Bot-Sperren.

Optional kann pro Quelle ein echter Browser (Playwright) genutzt werden, wenn ein Portal
seine Ergebnisse erst per JavaScript nachlädt. Sperren/Captchas werden NICHT umgangen –
gesperrte Quellen werden im Bericht gemeldet (Alternative: E-Mail-Suchaufträge).
"""
from __future__ import annotations

import random
import re
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlparse
from urllib.robotparser import RobotFileParser

import requests

ROBOTS_AGENT = "LF10-Suchbot"
_BLOCK_HINTS = re.compile(
    r"captcha|are you a robot|bist du ein mensch|zugriff verweigert|access denied|"
    r"unusual traffic|ungewöhnliche aktivität|cf-chl-|challenge-platform|px-captcha|"
    r"request unsuccessful\. incapsula|_Incapsula_Resource",
    re.I,
)


class FetchError(Exception):
    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind  # blockiert | robots | http | netzwerk


@dataclass
class FetchSettings:
    user_agent: str
    delay_min: float = 4.0
    delay_max: float = 8.0
    timeout: float = 30.0
    respect_robots: bool = True
    retries: int = 2


class Fetcher:
    def __init__(self, settings: FetchSettings, log=print):
        self.s = settings
        self.log = log
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": settings.user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "de-DE,de;q=0.9,en;q=0.6",
            }
        )
        self._robots: dict[str, tuple[RobotFileParser, FetchError | None]] = {}
        self._last_hit: dict[str, float] = {}
        self._blocked_hosts: set[str] = set()
        self._browser = None
        self._pw = None

    # ------------------------------------------------------------------ robots.txt
    def check_robots(self, url: str) -> None:
        """Wirft FetchError, wenn robots.txt den Abruf untersagt oder nicht prüfbar ist."""
        p = urlparse(url)
        if p.scheme == "file" or not self.s.respect_robots:
            return
        base = f"{p.scheme}://{p.netloc}"
        if base not in self._robots:
            rp, problem = RobotFileParser(), None
            try:
                self._wait(p.netloc)
                r = self.session.get(base + "/robots.txt", timeout=self.s.timeout)
                if r.status_code in (401, 403, 429):
                    problem = FetchError("blockiert", f"Portal sperrt automatisierte Abrufe (robots.txt: HTTP {r.status_code})")
                elif r.status_code >= 500:
                    # RFC 9309: robots.txt nicht abrufbar -> vorsichtshalber nicht crawlen
                    problem = FetchError("netzwerk", f"robots.txt nicht abrufbar (HTTP {r.status_code}) – übersprungen")
                elif r.status_code >= 400:
                    rp.allow_all = True  # keine robots.txt vorhanden -> alles erlaubt
                else:
                    rp.parse(r.text.splitlines())
            except requests.RequestException as exc:
                problem = FetchError("netzwerk", f"Portal nicht erreichbar ({type(exc).__name__})")
            self._robots[base] = (rp, problem)
        rp, problem = self._robots[base]
        if problem is not None:
            if problem.kind == "blockiert":
                self._blocked_hosts.add(p.netloc)
            raise FetchError(problem.kind, str(problem))
        if not rp.can_fetch(ROBOTS_AGENT, url):
            raise FetchError("robots", "robots.txt des Portals untersagt diesen Abruf")

    # ---------------------------------------------------------------------- Pausen
    def _wait(self, host: str) -> None:
        last = self._last_hit.get(host)
        if last is not None:
            pause = random.uniform(self.s.delay_min, self.s.delay_max)
            remaining = pause - (time.monotonic() - last)
            if remaining > 0:
                time.sleep(remaining)
        self._last_hit[host] = time.monotonic()

    # ----------------------------------------------------------------------- Abruf
    def get(self, url: str, browser: bool = False) -> str:
        p = urlparse(url)
        if p.scheme == "file":
            try:
                return Path(unquote(p.path)).read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                raise FetchError("http", f"Datei nicht lesbar: {exc}") from exc
        if p.netloc in self._blocked_hosts:
            raise FetchError("blockiert", f"{p.netloc} hat diesen Lauf bereits gesperrt")
        self.check_robots(url)
        if browser:
            return self._get_browser(url)

        last_exc: Exception | None = None
        for attempt in range(self.s.retries + 1):
            self._wait(p.netloc)
            try:
                r = self.session.get(url, timeout=self.s.timeout)
            except requests.RequestException as exc:
                last_exc = exc
                time.sleep(2 ** attempt * 2)
                continue
            if r.status_code in (403, 429) or (r.status_code == 503 and _BLOCK_HINTS.search(r.text[:20000])):
                self._blocked_hosts.add(p.netloc)
                raise FetchError("blockiert", f"HTTP {r.status_code} – Portal blockiert automatisierte Abrufe")
            if r.status_code >= 500:
                last_exc = FetchError("http", f"HTTP {r.status_code}")
                time.sleep(2 ** attempt * 2)
                continue
            if r.status_code >= 400:
                raise FetchError("http", f"HTTP {r.status_code}")
            if not r.encoding or r.encoding.lower() == "iso-8859-1":
                r.encoding = r.apparent_encoding or "utf-8"
            html = r.text
            if len(html) < 15000 and _BLOCK_HINTS.search(html):
                self._blocked_hosts.add(p.netloc)
                raise FetchError("blockiert", "Captcha/Bot-Schutz erkannt")
            return html
        if isinstance(last_exc, FetchError):
            raise last_exc
        raise FetchError("netzwerk", str(last_exc))

    def _get_browser(self, url: str) -> str:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise FetchError(
                "netzwerk",
                "Browser-Modus braucht Playwright: pip install playwright && playwright install chromium",
            ) from exc
        if self._browser is None:
            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch(headless=True)
        host = urlparse(url).netloc
        self._wait(host)
        page = self._browser.new_page(user_agent=self.s.user_agent, locale="de-DE")
        try:
            resp = page.goto(url, wait_until="domcontentloaded", timeout=self.s.timeout * 1000)
            page.wait_for_timeout(2500)
            html = page.content()
            status = resp.status if resp else 200
        finally:
            page.close()
        if status in (403, 429) or (len(html) < 15000 and _BLOCK_HINTS.search(html)):
            self._blocked_hosts.add(host)
            raise FetchError("blockiert", f"HTTP {status} / Bot-Schutz im Browser-Modus")
        return html

    def close(self) -> None:
        if self._browser is not None:
            self._browser.close()
            self._pw.stop()
            self._browser = None
