"""Uruchamiany przez GitHub Actions: pobiera ceny akcji/ETF z Yahoo dla pozycji z data.enc
i zapisuje je zaszyfrowane w prices.enc (ten sam klucz co data.enc - sekret APP_KEY).

Logi publicznego repozytorium widzi kazdy, wiec skrypt NIE wypisuje tickerow ani cen.
"""
import base64
import json
import os
import sys
import time
from datetime import datetime, timezone

import requests
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

UA = {"User-Agent": "Mozilla/5.0 (portfolio-sheet)"}
b64d = base64.b64decode
b64e = lambda b: base64.b64encode(b).decode()


def dec(enc, key):
    return json.loads(AESGCM(key).decrypt(b64d(enc["iv"]), b64d(enc["ct"]), None))


def yahoo(sym):
    last = None
    for host in ("query1", "query2"):
        for attempt in range(2):
            try:
                r = requests.get(f"https://{host}.finance.yahoo.com/v8/finance/chart/{sym}",
                                 params={"range": "1d", "interval": "1d"}, headers=UA, timeout=15)
                if r.status_code == 429:
                    time.sleep(3 + 3 * attempt); continue
                r.raise_for_status()
                m = r.json()["chart"]["result"][0]["meta"]
                p, c = float(m["regularMarketPrice"]), m.get("currency", "")
                if c in ("GBp", "GBX"):
                    p, c = p / 100, "GBP"
                elif c == "ZAc":
                    p, c = p / 100, "ZAR"
                elif c == "ILA":
                    p, c = p / 100, "ILS"
                return [p, c.upper(), int(m.get("regularMarketTime") or 0)]
            except Exception as e:
                last = e
    raise last or RuntimeError("brak danych")


def main():
    key_b64 = os.environ.get("APP_KEY", "").strip()
    if not key_b64:
        print("Brak sekretu APP_KEY"); return 1
    key = b64d(key_b64)
    enc = json.load(open("data.enc", encoding="utf-8"))
    data = dec(enc, key)
    tickers = sorted({p["tk"] for p in data.get("positions", []) if p.get("src") == "yahoo" and p.get("tk")})
    prices, bad = {}, 0
    for t in tickers:
        try:
            prices[t] = yahoo(t)
        except Exception:
            bad += 1
        time.sleep(0.4)
    print(f"Pobrano ceny: {len(prices)}/{len(tickers)}, błędy: {bad}")
    if not prices:
        return 1
    # kursy walut na zywo: 1 jednostka = X EUR (jak w arkuszu)
    curs = {p.get("cur") for p in data.get("positions", [])} | set(data.get("fx", {})) | {data.get("base")}
    fx = {"EUR": 1.0}
    for c in sorted(x for x in curs if x and x != "EUR"):
        try:
            p, cur, _ = yahoo(f"{c}EUR=X")
            if cur == "EUR" and p > 0:
                fx[c] = p
        except Exception:
            pass
        time.sleep(0.3)
    print(f"Kursy walut: {len(fx) - 1}")
    # bez zmian (np. gielda zamknieta) -> nie nadpisuj pliku, zeby nie robic pustych commitow
    if os.path.exists("prices.enc"):
        try:
            old = dec(json.load(open("prices.enc", encoding="utf-8")), key)
            if old.get("prices") == prices and old.get("fx") == fx:
                print("Ceny bez zmian"); return 0
        except Exception:
            pass
    out = {"v": 1, "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "prices": prices, "fx": fx}
    iv = os.urandom(12)
    ct = AESGCM(key).encrypt(iv, json.dumps(out).encode(), None)
    with open("prices.enc", "w", encoding="utf-8") as f:
        json.dump({"v": 1, "kdf": enc.get("kdf"), "iter": enc.get("iter"), "salt": enc.get("salt"),
                   "iv": b64e(iv), "ct": b64e(ct)}, f)
    print("Zapisano nowe ceny")
    return 0


if __name__ == "__main__":
    sys.exit(main())
