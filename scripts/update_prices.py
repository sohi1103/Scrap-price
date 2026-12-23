#!/usr/bin/env python3
"""오늘의 단가표 — 매일 아침 6시(KST) 시세 자동 수집.

GitHub Actions(.github/workflows/update-prices.yml)에서 하루 한 번 실행된다.
- 국내 공개 고시가: gomulprice.com 첫 화면의 JSON-LD(Dataset)에서 14개 품목 추출
- 환율: open.er-api.com USD→KRW
- 국제 시세: Sina Finance LME(구리·니켈·알루미늄·아연·납)와 런던 금·은

원칙: 하나라도 이상하면 기존 값을 그대로 둔다. 0원·빈값으로 덮어쓰지 않는다.
표준 라이브러리만 사용한다.
"""
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRICES_PATH = os.path.join(ROOT, "prices.json")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

GOMUL_URL = "https://gomulprice.com/"
FX_URL = "https://open.er-api.com/v6/latest/USD"
SINA_URL = "https://hq.sinajs.cn/list=hf_CAD,hf_AHD,hf_ZSD,hf_PBD,hf_NID,hf_XAU,hf_XAG"

REF_SOURCE = "GOMUL Price(gomulprice.com) 국내 유통 공개 고시가"
INTL_SOURCE = "LME·런던 현물 자동 수집"

# 앱(scrap-price) key ↔ 앱 표시 이름 ↔ gomulprice 품목 이름
REF_ITEMS = [
    ("copperA", "구리 A동(꽈베기)", "A동(꽈베기)"),
    ("copperB", "구리 상동", "상동"),
    ("copperC", "구리 파동", "파동"),
    ("brassA", "신주 절봉", "신주(절봉)"),
    ("brassB", "신주 주물", "신주(주물)"),
    ("brassC", "신주 노베1", "신주(노베1)"),
    ("st304", "스텐304(A)", "스텐304(A)"),
    ("st316", "스텐316(A)", "스텐316(A)"),
    ("aluA", "알루미늄 샤시(A)", "샤시(A)"),
    ("zinc", "아연", "아연"),
    ("ironNew", "고철 생철a", "생철a"),
    ("ironHeavyA", "고철 중량a", "중량a"),
    ("ironHeavyB", "고철 중량b", "중량b"),
    ("ironLightA", "고철 경량a", "경량a"),
]
MIN_DOMESTIC_ITEMS = 10
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Sina Finance 외부 시세 코드: (코드, 이름, 영문, 구분, 최소, 최대)
SINA_ITEMS = [
    ("hf_CAD", "구리", "Copper", "base", 2000, 40000),
    ("hf_NID", "니켈", "Nickel", "base", 3000, 60000),
    ("hf_AHD", "알루미늄", "Aluminum", "base", 500, 10000),
    ("hf_ZSD", "아연", "Zinc", "base", 500, 10000),
    ("hf_PBD", "납", "Lead", "base", 500, 10000),
    ("hf_XAU", "금", "Gold", "precious", 500, 20000),
    ("hf_XAG", "은", "Silver", "precious", 5, 200),
]


def log(msg):
    print(msg, flush=True)


def norm(s):
    s = str(s or "").replace("（", "(").replace("）", ")")
    return re.sub(r"\s+", "", s).lower()


def http_get(url, headers=None, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return res.read()


def json_differs(a, b):
    return json.dumps(a, sort_keys=True, ensure_ascii=False) != json.dumps(b, sort_keys=True, ensure_ascii=False)


# ───────────────────── 국내 공개 고시가 ─────────────────────

def fetch_gomul_ref():
    try:
        raw = http_get(GOMUL_URL)
    except Exception as e:  # noqa: BLE001
        log(f"[gomul] 요청 실패: {e}")
        return {}
    html_text = raw.decode("utf-8", errors="replace")
    m = re.search(r'<script[^>]*id="gomul-live-price-dataset"[^>]*>(.*?)</script>', html_text, re.S)
    if not m:
        log("[gomul] JSON-LD 시세표를 찾지 못했어요 — 기존 값 유지")
        return {}
    try:
        data = json.loads(m.group(1))
    except Exception as e:  # noqa: BLE001
        log(f"[gomul] JSON 해석 실패: {e} — 기존 값 유지")
        return {}
    measured = data.get("variableMeasured")
    if not isinstance(measured, list):
        log("[gomul] variableMeasured 없음 — 기존 값 유지")
        return {}
    by_norm = {}
    for row in measured:
        if isinstance(row, dict):
            by_norm.setdefault(norm(row.get("name")), row)
    fresh = {}
    for key, _label, gomul_name in REF_ITEMS:
        row = by_norm.get(norm(gomul_name))
        if not row:
            continue
        try:
            value = float(row.get("value"))
        except (TypeError, ValueError):
            continue
        if not (0 < value < 500000):
            continue
        date = str(row.get("validFrom") or "")[:10]
        if not DATE_RE.match(date):
            date = ""
        fresh[key] = {"price": int(round(value)), "date": date}
    log(f"[gomul] {len(fresh)}/{len(REF_ITEMS)}개 품목 읽음")
    return fresh


def build_ref(prices, fresh, today):
    old = prices.get("scrap_ref_prices")
    old = old if isinstance(old, dict) else {}
    old_items = {it.get("key"): it for it in (old.get("items") or []) if isinstance(it, dict)}
    if len(fresh) < MIN_DOMESTIC_ITEMS:
        log(f"[gomul] 읽은 품목이 {len(fresh)}개뿐이라 국내 시세는 건너뜁니다 (기존 값 유지)")
        return None
    dates = sorted(v["date"] for v in fresh.values() if v["date"])
    date = dates[-1] if dates else today.strftime("%Y-%m-%d")

    hist = prices.get("scrap_ref_history")
    if isinstance(hist, list):
        hist = [h for h in hist if isinstance(h, dict) and DATE_RE.match(str(h.get("date", "")))]
    else:
        hist = []
    snap = {str(h.get("date")): h for h in hist}
    prev_dates = [d for d in sorted(snap) if d < date]
    prev_snap = snap[prev_dates[-1]] if prev_dates else None

    items = []
    for key, label, _gomul in REF_ITEMS:
        price = None
        if key in fresh:
            price = fresh[key]["price"]
        else:
            old_it = old_items.get(key) or {}
            p = old_it.get("price")
            if isinstance(p, (int, float)) and 0 < p < 500000:
                price = int(round(p))
        if price is None:
            continue
        prev = None
        if prev_snap:
            pv = prev_snap.get(key)
            if isinstance(pv, (int, float)) and 0 < pv < 500000:
                prev = int(round(pv))
        items.append({"key": key, "name": label, "price": price, "prev": prev})
    if len(items) < MIN_DOMESTIC_ITEMS:
        log("[gomul] 유효한 품목이 너무 적어 국내 시세는 건너뜁니다 (기존 값 유지)")
        return None

    new_ref = {"date": date, "source": REF_SOURCE, "items": items}

    day_snap = {"date": date}
    for it in items:
        day_snap[it["key"]] = it["price"]
    new_hist = [h for h in hist if str(h.get("date")) != date]
    new_hist.append(day_snap)
    new_hist.sort(key=lambda h: str(h.get("date")))
    new_hist = new_hist[-400:]
    return new_ref, new_hist


# ───────────────────── 환율 ─────────────────────

def build_fx(now):
    try:
        data = json.loads(http_get(FX_URL).decode("utf-8", errors="replace"))
    except Exception as e:  # noqa: BLE001
        log(f"[fx] 요청 실패: {e}")
        return None
    if data.get("result") != "success":
        log(f"[fx] 응답 오류: {data.get('result')} — 기존 값 유지")
        return None
    try:
        rate = float((data.get("rates") or {}).get("KRW"))
    except (TypeError, ValueError):
        log("[fx] KRW 환율 없음 — 기존 값 유지")
        return None
    if not (500 < rate < 3000):
        log(f"[fx] 환율이 이상해요({rate}) — 기존 값 유지")
        return None
    date = now.strftime("%Y-%m-%d")
    ts = data.get("time_last_update_unix")
    if isinstance(ts, (int, float)) and ts > 0:
        try:
            date = datetime.fromtimestamp(ts, KST).strftime("%Y-%m-%d")
        except (OverflowError, OSError, ValueError):
            pass
    log(f"[fx] 1달러 = {rate:.2f}원 ({date})")
    return {"rate": round(rate, 1), "date": date, "source": "open.er-api.com 실시간 환율 (USD→KRW)"}


# ───────────────────── 국제 시세 (Sina Finance) ─────────────────────

def _num(s):
    try:
        v = float(str(s).strip())
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def parse_sina_item(f, name, en, lo, hi):
    cur = _num(f[0])
    if cur is None or not (lo <= cur <= hi):
        return None, ""
    bid = _num(f[2]) if len(f) > 2 else None
    ask = _num(f[3]) if len(f) > 3 else None
    if bid is None or not (lo <= bid <= hi):
        bid = cur
    if ask is None or not (lo <= ask <= hi):
        ask = bid
    prev = _num(f[7]) if len(f) > 7 else None
    if prev is None or prev <= 0:
        prev = _num(f[1]) if len(f) > 1 else None
    change = round(cur - prev, 2) if prev and prev > 0 else None
    date = str(f[12] if len(f) > 12 else "").strip()
    clock = str(f[6] if len(f) > 6 else "").strip()[:5]
    t = ""
    if DATE_RE.match(date) and re.match(r"^\d{2}:\d{2}$", clock):
        try:
            # Sina 시각은 베이징(UTC+8) → 한국(UTC+9)으로 +1시간
            dt = datetime.strptime(f"{date} {clock}", "%Y-%m-%d %H:%M").replace(
                tzinfo=timezone(timedelta(hours=8)))
            t = dt.astimezone(KST).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            t = ""
    return {"name": name, "en": en, "bid": round(bid, 2), "ask": round(ask, 2), "change": change}, t


def fetch_sina():
    try:
        raw = http_get(SINA_URL, headers={"Referer": "https://finance.sina.com.cn/"})
    except Exception as e:  # noqa: BLE001
        log(f"[intl] Sina 요청 실패: {e}")
        return {}
    text = raw.decode("gbk", errors="replace")
    rows = {}
    for m in re.finditer(r'var\s+hq_str_(\w+)="([^"]*)"', text):
        code, body = m.group(1), m.group(2)
        f = body.split(",")
        if len(f) >= 14:
            rows[code] = f
    log(f"[intl] Sina 응답 {len(rows)}종")
    return rows


def build_intl(prices):
    rows = fetch_sina()
    if not rows:
        log("[intl] 국제 시세를 읽지 못했어요 — 기존 값 유지")
        return None
    old = prices.get("scrap_intl_prices")
    old = old if isinstance(old, dict) else {}
    old_base = {it.get("name"): it for it in (old.get("base") or []) if isinstance(it, dict)}
    old_precious = {it.get("name"): it for it in (old.get("precious") or []) if isinstance(it, dict)}

    base, precious, times = [], [], []
    for code, name, en, kind, lo, hi in SINA_ITEMS:
        f = rows.get(code)
        item, t = (parse_sina_item(f, name, en, lo, hi) if f else (None, ""))
        if t:
            times.append(t)
        if item is None:
            prev_item = (old_base if kind == "base" else old_precious).get(name)
            if prev_item:
                item = prev_item
                log(f"[intl] {name}: 이번에 못 읽어 기존 값 유지")
        if item is None:
            continue
        (base if kind == "base" else precious).append(item)
    if len(base) < 3:
        log(f"[intl] 비철금속을 충분히 읽지 못했어요({len(base)}종) — 기존 값 유지")
        return None
    time_txt = max(times) if times else str(old.get("time") or "")[:24]
    return {"time": time_txt[:24], "source": INTL_SOURCE, "note": "", "base": base, "precious": precious}


def build_intl_history(prices, intl):
    hist = prices.get("scrap_intl_history")
    if isinstance(hist, list):
        hist = [h for h in hist if isinstance(h, dict) and DATE_RE.match(str(h.get("date", "")))]
    else:
        hist = []
    date = str(intl.get("time", ""))[:10]
    if not DATE_RE.match(date):
        date = datetime.now(KST).strftime("%Y-%m-%d")
    entry = {"date": date}
    for it in intl.get("base", []):
        mid = round((it["bid"] + it["ask"]) / 2, 2)
        if it.get("name") == "구리":
            entry["copper"] = mid
        elif it.get("name") == "니켈":
            entry["nickel"] = mid
    if "copper" not in entry and "nickel" not in entry:
        return None
    out = [h for h in hist if str(h.get("date")) != date]
    out.append(entry)
    out.sort(key=lambda h: str(h.get("date")))
    return out[-400:]


# ───────────────────────── main ─────────────────────────

def main():
    now = datetime.now(KST)
    try:
        with open(PRICES_PATH, encoding="utf-8") as f:
            prices = json.load(f)
    except FileNotFoundError:
        prices = {}
    except Exception as e:  # noqa: BLE001
        log(f"[prices.json] 읽기 실패: {e}")
        sys.exit(1)
    if not isinstance(prices, dict):
        prices = {}

    changed = []

    fresh = fetch_gomul_ref()
    built = build_ref(prices, fresh, now) if fresh else None
    if built:
        new_ref, new_hist = built
        if json_differs(prices.get("scrap_ref_prices"), new_ref):
            prices["scrap_ref_prices"] = new_ref
            changed.append("국내 참고 시세")
        if json_differs(prices.get("scrap_ref_history"), new_hist):
            prices["scrap_ref_history"] = new_hist
            changed.append("국내 시세 이력")
        if prices.get("updated_at") != new_ref["date"]:
            prices["updated_at"] = new_ref["date"]

    fx = build_fx(now)
    if fx and json_differs(prices.get("scrap_fx"), fx):
        prices["scrap_fx"] = fx
        changed.append("환율")

    intl = build_intl(prices)
    if intl and json_differs(prices.get("scrap_intl_prices"), intl):
        prices["scrap_intl_prices"] = intl
        changed.append("국제 시세")
        ih = build_intl_history(prices, intl)
        if ih and json_differs(prices.get("scrap_intl_history"), ih):
            prices["scrap_intl_history"] = ih
            changed.append("국제 시세 이력")

    if changed:
        prices["generated_at"] = now.isoformat(timespec="seconds")
        tmp = PRICES_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(prices, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, PRICES_PATH)
        log("업데이트: " + ", ".join(changed))
    else:
        log("바뀐 시세 없음 — prices.json 그대로 둡니다.")


if __name__ == "__main__":
    main()
