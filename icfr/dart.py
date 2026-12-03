"""OpenDART 호출. 사양은 OpenDART 개발가이드(opendart.fss.or.kr/guide) 기준.

- api/corpCode.xml : 고유번호 zip
- api/list.json    : 공시검색
- api/document.xml : 공시서류원본파일 zip
"""
import json
import re
import threading
import time
from datetime import datetime, timedelta, timezone

import requests

BASE = "https://opendart.fss.or.kr/api/"
KST = timezone(timedelta(hours=9))


class DailyLimitReached(Exception):
    pass


class DartError(Exception):
    def __init__(self, status, message):
        super().__init__(f"{status} {message}")
        self.status = status
        self.message = message


class Dart:
    def __init__(self, key: str, con, settings: dict):
        self._key = key
        self.con = con
        self.daily_limit = settings["api"]["daily_limit"]
        self.delay = settings["api"]["delay_seconds"]
        self.timeout = settings["api"]["timeout_seconds"]
        self.session = requests.Session()
        self._last = 0.0
        self._lock = threading.Lock()

    # 호출 수 관리 ------------------------------------------------------
    @staticmethod
    def today() -> str:
        return datetime.now(KST).strftime("%Y-%m-%d")

    def calls_today(self) -> int:
        r = self.con.execute("SELECT COUNT(*) FROM api_calls WHERE kst_date=?", (self.today(),)).fetchone()
        return r[0]

    def _log(self, endpoint, params, status):
        safe = {k: v for k, v in params.items() if k != "crtfc_key"}
        self.con.execute(
            "INSERT INTO api_calls(kst_date, ts, endpoint, params, status) VALUES (?,?,?,?,?)",
            (self.today(), datetime.now(KST).isoformat(timespec="seconds"), endpoint,
             json.dumps(safe, ensure_ascii=False), status),
        )
        self.con.commit()

    def _get(self, endpoint, params):
        if self.calls_today() >= self.daily_limit:
            raise DailyLimitReached(f"오늘 호출 {self.calls_today()}건으로 설정 한도 {self.daily_limit}건에 도달")
        wait = self.delay - (time.time() - self._last)
        if wait > 0:
            time.sleep(wait)
        full = dict(params, crtfc_key=self._key)
        for attempt in range(4):
            try:
                resp = self.session.get(BASE + endpoint, params=full, timeout=self.timeout)
                break
            except requests.RequestException as e:
                if attempt == 3:
                    # 예외 메시지에 URL(키 포함)이 들어갈 수 있어 가린다
                    raise RuntimeError(f"{endpoint} 네트워크 오류: {type(e).__name__}") from None
                time.sleep(2 ** attempt)
        self._last = time.time()
        return resp

    # 개별 API --------------------------------------------------------
    def list_json(self, **params) -> dict:
        return self.json("list.json", **params)

    def json(self, endpoint, **params) -> dict:
        resp = self._get(endpoint, params)
        d = resp.json()
        self._log(endpoint, params, d.get("status"))
        if d.get("status") == "020":
            raise DailyLimitReached(d.get("message"))
        if d.get("status") not in ("000", "013"):
            raise DartError(d.get("status"), d.get("message"))
        return d

    def fetch_zip_raw(self, rcept_no: str):
        """여러 스레드에서 동시에 부를 수 있는 원문 다운로드. DB를 건드리지 않는다.
        반환: (status, message, content). 정상이면 status '000'."""
        with self._lock:  # 호출 시작 간격만 맞춘다
            wait = self.delay - (time.time() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.time()
        try:
            resp = requests.get(BASE + "document.xml", params={"crtfc_key": self._key, "rcept_no": rcept_no},
                                timeout=self.timeout)
        except requests.RequestException as e:
            return "neterr", type(e).__name__, None
        content = resp.content
        if content[:2] == b"PK":
            return "000", None, content
        text = content.decode("utf-8", "ignore")
        m = re.search(r"<status>(.*?)</status>.*?<message>(.*?)</message>", text, re.S)
        if m:
            return m.group(1), m.group(2), None
        try:
            j = json.loads(text)
            return j.get("status", "error"), j.get("message"), None
        except ValueError:
            return "error", text[:200], None

    def log_call(self, endpoint, params, status):
        self._log(endpoint, params, status)

    def binary(self, endpoint, **params) -> bytes:
        """zip을 돌려준다. 오류면 DartError."""
        resp = self._get(endpoint, params)
        content = resp.content
        if content[:2] == b"PK":
            self._log(endpoint, params, "000")
            return content
        # 오류 응답은 XML 또는 JSON
        text = content.decode("utf-8", "ignore")
        status, message = "error", text[:200]
        import re
        m = re.search(r"<status>(.*?)</status>.*?<message>(.*?)</message>", text, re.S)
        if m:
            status, message = m.group(1), m.group(2)
        else:
            try:
                j = json.loads(text)
                status, message = j.get("status", status), j.get("message", message)
            except ValueError:
                pass
        self._log(endpoint, params, status)
        if status == "020":
            raise DailyLimitReached(message)
        raise DartError(status, message)
