#!/usr/bin/env python3
"""일구 단기예보 모으기 (하루 두 번 GitHub Actions가 실행: 오전 5시·오후 5시 발표분)

전국 읍·면·동 격자(tools/fc_grids.json, 약 1,600곳)의 단기예보를 받아
시·도마다 파일 하나로 묶어 data/fc/에 써요. 앱은 내 시·도 파일만 받아 내 격자를 찾아 써요.
  data/fc/index.json   {"base":"202612270500","f":{"전남":"s13.json",...}}
  data/fc/s13.json     {"base":...,"g":{"60,61":{"2026-12-27":[최고,최저,강수확률,하늘,강수형태,첫시각],...}}}
  하늘: 1 맑음 3 구름많음 4 흐림 / 강수형태: 0 없음 1 비 2 비·눈 3 눈 4 소나기
인증키는 환경변수 ASOS_KEY로만 받아요(저장소 비밀값 KMA_KEY). 파일에는 적지 않아요.
"""
import json, os, sys, time, urllib.parse, urllib.request, urllib.error
from collections import Counter, defaultdict
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
HOSTS = ["https://apis.data.go.kr", "http://apis.data.go.kr"]   # https가 막히면 http로
PATH = "/1360000/VilageFcstInfoService_2.0/getVilageFcst"
BASE = HOSTS[0] + PATH
TIMEOUT = 60
TIMES = ["0200", "0500", "0800", "1100", "1400", "1700", "2000", "2300"]

def base_now(now):
    t = now - timedelta(minutes=15)           # 발표 뒤 10분쯤부터 받을 수 있어요
    for hh in reversed(TIMES):
        if t.strftime("%H%M") >= hh:
            return t.strftime("%Y%m%d"), hh
    y = t - timedelta(days=1)
    return y.strftime("%Y%m%d"), "2300"

def url(key, bd, bt, nx, ny, rows=1000):
    k = key if "%" in key else urllib.parse.quote(key, safe="")
    q = urllib.parse.urlencode({"pageNo": 1, "numOfRows": rows, "dataType": "JSON",
                                "base_date": bd, "base_time": bt, "nx": nx, "ny": ny})
    return f"{BASE}?serviceKey={k}&{q}"

def get(u, tries=4):
    last = ""
    for i in range(tries):
        try:
            with urllib.request.urlopen(u, timeout=TIMEOUT) as r:
                raw = r.read().decode("utf-8", "replace")
            j = json.loads(raw)
            h = j.get("response", {}).get("header", {})
            if str(h.get("resultCode")) == "00":
                it = j["response"]["body"]["items"]["item"]
                return it if isinstance(it, list) else [it]
            last = f"{h.get('resultCode')} {h.get('resultMsg')}"
            if str(h.get("resultCode")) in ("20", "22", "30", "31", "32", "33"):   # 인증키·승인·한도 문제는 다시 해도 같아요
                raise RuntimeError(last)
        except json.JSONDecodeError:
            last = "JSON이 아닌 응답: " + raw[:160].replace("\n", " ")
            if "SERVICE_KEY" in raw or "LIMITED" in raw:
                raise RuntimeError(last)
        except (urllib.error.URLError, TimeoutError, KeyError, TypeError) as e:
            last = f"실패: {getattr(e, 'reason', e)}"
        time.sleep(1.5 * (i + 1))
    raise RuntimeError(last)

def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None

def summarize(items):
    """날마다 [최고, 최저, 강수확률, 하늘, 강수형태, 첫 시각]"""
    by = defaultdict(lambda: defaultdict(dict))
    for it in items:
        by[it["fcstDate"]][it["fcstTime"]][it["category"]] = it["fcstValue"]
    out = {}
    for d, hrs in sorted(by.items()):
        tmp = [num(v.get("TMP")) for v in hrs.values() if num(v.get("TMP")) is not None]
        if not tmp:
            continue
        tmx = next((num(v["TMX"]) for v in hrs.values() if "TMX" in v), None)
        tmn = next((num(v["TMN"]) for v in hrs.values() if "TMN" in v), None)
        tmx = tmx if tmx is not None else max(tmp)
        tmn = tmn if tmn is not None else min(tmp)
        day = {h: v for h, v in hrs.items() if "0600" <= h <= "2100"} or hrs
        pop = max(int(num(v.get("POP")) or 0) for v in day.values())
        ptys = [int(num(v.get("PTY")) or 0) for v in day.values()]
        pty = max(ptys, key=lambda p: (p != 0, ptys.count(p))) if any(ptys) else 0
        skys = Counter(int(num(v.get("SKY")) or 1) for h, v in hrs.items() if "0900" <= h <= "1800" and v.get("SKY")) or Counter([1])
        out[f"{d[:4]}-{d[4:6]}-{d[6:]}"] = [round(tmx), round(tmn), pop, skys.most_common(1)[0][0], pty, min(hrs)]
    return out

def probe(key, bd, bt):
    """처음에 한 곳만 작게 불러 보고, 되는 주소(https/http)를 골라요. 안 되면 까닭을 적고 바로 멈춰요."""
    global BASE
    notes = []
    for h in HOSTS:
        BASE = h + PATH
        t0 = time.time()
        try:
            n = len(get(url(key, bd, bt, 60, 127, rows=10), tries=1))
            print(f"[확인] {h} 응답 {time.time()-t0:.1f}초, 항목 {n}개 → 이 주소로 받아요")
            return
        except Exception as e:
            notes.append(f"{h}: {e} ({time.time()-t0:.1f}초)")
            print("[확인]", notes[-1])
    # 비교용: 같은 서버의 기온(ASOS) 서비스는 되는지
    try:
        a = "https://apis.data.go.kr/1360000/AsosDalyInfoService/getWthrDataList"
        k = key if "%" in key else urllib.parse.quote(key, safe="")
        y = (datetime.now() - timedelta(days=2)).strftime("%Y%m%d")
        u = f"{a}?serviceKey={k}&pageNo=1&numOfRows=1&dataType=JSON&dataCd=ASOS&dateCd=DAY&startDt={y}&endDt={y}&stnIds=108"
        t0 = time.time()
        with urllib.request.urlopen(u, timeout=TIMEOUT) as r:
            r.read()
        notes.append(f"비교: 기온(ASOS) 서비스는 {time.time()-t0:.1f}초에 응답해요")
    except Exception as e:
        notes.append(f"비교: 기온(ASOS) 서비스도 안 돼요: {e}")
    sys.exit("단기예보 서버에 닿지 않아요.\n" + "\n".join(notes))

def main():
    key = os.environ.get("ASOS_KEY", "").strip()
    if not key:
        sys.exit("인증키가 없어요. 저장소 Settings > Secrets > Actions에 KMA_KEY를 넣어 주세요.")
    grids = json.load(open(os.path.join(HERE, "tools", "fc_grids.json"), encoding="utf-8"))  # {"전남":[[60,61],...]}
    bd, bt = base_now(datetime.now())
    print(f"발표 {bd} {bt}")
    probe(key, bd, bt)
    outdir = os.path.join(HERE, "data", "fc"); os.makedirs(outdir, exist_ok=True)
    idx, ok, bad = {"base": bd + bt, "f": {}}, 0, []
    for n, (sido, gs) in enumerate(sorted(grids.items()), 1):
        g = {}
        for nx, ny in gs:
            try:
                g[f"{nx},{ny}"] = summarize(get(url(key, bd, bt, nx, ny))); ok += 1
            except Exception as e:
                bad.append(f"{sido} {nx},{ny}: {e}")
                if not ok and len(bad) >= 5:              # 처음 5곳이 다 안 되면 더 해도 같아요: 바로 멈춰요
                    sys.exit("처음 5곳이 모두 실패했어요. 단기예보 승인이 아직 반영 안 됐거나(신청 뒤 1~2시간 걸려요) 인증키 문제예요.\n" + "\n".join(bad))
            time.sleep(0.05)
        if g:
            f = f"s{n:02d}.json"
            json.dump({"base": bd + bt, "g": g}, open(os.path.join(outdir, f), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
            idx["f"][sido] = f
    for b in bad[:20]:
        print("[실패]", b)
    if not ok:
        sys.exit("모든 격자에서 실패했어요. 단기예보 활용신청이 승인됐는지, 인증키를 확인해 주세요.")
    json.dump(idx, open(os.path.join(outdir, "index.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"완료: 격자 {ok}곳, 실패 {len(bad)}곳")

if __name__ == "__main__":
    main()
