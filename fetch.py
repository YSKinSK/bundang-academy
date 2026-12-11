"""나이스 학원교습소정보 API에서 분당구 학원만 모아 _site/data.json 으로 저장합니다."""
import datetime, json, math, os, re, sys, time, urllib.parse, urllib.request

URL = "https://open.neis.go.kr/hub/acaInsTiInfo"
SIZE = 1000


def get_page(key, page):
    query = urllib.parse.urlencode({"KEY": key, "Type": "json", "pIndex": page,
                                    "pSize": SIZE, "ATPT_OFCDC_SC_CODE": "J10"})  # J10 = 경기도
    for attempt in range(3):
        try:
            with urllib.request.urlopen(f"{URL}?{query}", timeout=60) as res:
                return json.load(res)
        except Exception as e:
            print(f"{page}쪽 요청 실패({attempt + 1}/3): {type(e).__name__}")
            time.sleep(5)
    sys.exit("API에 접속하지 못했습니다.")


def fetch_all(key, getter=get_page):
    rows, page = [], 1
    while True:
        body = getter(key, page)
        if "acaInsTiInfo" not in body:
            result = body.get("RESULT", {})
            if result.get("CODE") == "INFO-200" and rows:  # 더 이상 데이터 없음
                return rows
            sys.exit(f"API 오류: {result.get('CODE')} {result.get('MESSAGE')}")
        head, data = body["acaInsTiInfo"]
        total = head["head"][0]["list_total_count"]
        rows += data["row"]
        if len(rows) >= total:
            return rows
        if len(data["row"]) < SIZE:  # 인증키가 잘못되면 일부만 돌아올 수 있음
            sys.exit(f"{total}건 중 {len(rows)}건만 받았습니다. 인증키를 확인하세요.")
        page += 1


def collect(rows):
    academies = {}
    for r in rows:
        v = lambda k: str(r.get(k) or "").strip()
        addr = f"{v('FA_RDNMA')} {v('FA_RDNDA')}".strip()
        if "분당구" not in addr or any(w in v("REG_STTUS_NM") for w in ("폐원", "폐소", "휴원", "휴소", "말소")):
            continue
        a = academies.setdefault(v("ACA_ASNUM") or v("ACA_NM") + addr, {
            "name": v("ACA_NM"), "addr": addr, "field": v("REALM_SC_NM"), "courses": [], "fees": []})
        course = v("LE_CRSE_NM") or v("LE_CRSE_LIST_NM")
        if course and course not in a["courses"]:
            a["courses"].append(course)
        fee = v("PSNBY_THCC_CNTNT")
        if v("THCC_OTHBC_YN") == "Y" and fee and fee not in a["fees"]:
            a["fees"].append(fee)
    return sorted(
        ({"name": a["name"], "addr": a["addr"], "field": a["field"],
          "course": ", ".join(a["courses"]), "fee": ", ".join(a["fees"])} for a in academies.values()),
        key=lambda x: x["name"])


JUSO = "https://business.juso.go.kr/addrlink/"
ROAD = re.compile(r"^.*?분당구\s+[가-힣0-9·.]+(?:로|길)(?:\s*\d+번?[가-힣]?길)?\s+(?:지하\s*)?\d+(?:-\d+)?")


def road_of(addr):
    m = ROAD.match(addr)
    return m.group(0) if m else re.split(r"[,(]", addr)[0].strip()


def utmk_to_wgs84(x, y):
    """UTM-K(EPSG:5179) 좌표를 위도·경도로 바꿉니다."""
    a, f, k0 = 6378137.0, 1 / 298.257222101, 0.9996
    lat0, lon0 = math.radians(38), math.radians(127.5)
    e2 = f * (2 - f)
    ep2 = e2 / (1 - e2)
    c0 = 1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256

    def arc(p):
        return a * (c0 * p
                    - (3 * e2 / 8 + 3 * e2 ** 2 / 32 + 45 * e2 ** 3 / 1024) * math.sin(2 * p)
                    + (15 * e2 ** 2 / 256 + 45 * e2 ** 3 / 1024) * math.sin(4 * p)
                    - (35 * e2 ** 3 / 3072) * math.sin(6 * p))

    mu = (arc(lat0) + (y - 2000000) / k0) / (a * c0)
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    p1 = (mu + (3 * e1 / 2 - 27 * e1 ** 3 / 32) * math.sin(2 * mu)
          + (21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32) * math.sin(4 * mu)
          + (151 * e1 ** 3 / 96) * math.sin(6 * mu) + (1097 * e1 ** 4 / 512) * math.sin(8 * mu))
    c = ep2 * math.cos(p1) ** 2
    t = math.tan(p1) ** 2
    n = a / math.sqrt(1 - e2 * math.sin(p1) ** 2)
    r = a * (1 - e2) / (1 - e2 * math.sin(p1) ** 2) ** 1.5
    d = (x - 1000000) / (n * k0)
    lat = p1 - (n * math.tan(p1) / r) * (d ** 2 / 2
          - (5 + 3 * t + 10 * c - 4 * c ** 2 - 9 * ep2) * d ** 4 / 24
          + (61 + 90 * t + 298 * c + 45 * t ** 2 - 252 * ep2 - 3 * c ** 2) * d ** 6 / 720)
    lon = lon0 + (d - (1 + 2 * t + c) * d ** 3 / 6
          + (5 - 2 * c + 28 * t - 3 * c ** 2 + 8 * ep2 + 24 * t ** 2) * d ** 5 / 120) / math.cos(p1)
    return round(math.degrees(lat), 6), round(math.degrees(lon), 6)


def juso_call(api, params):
    url = f"{JUSO}{api}?{urllib.parse.urlencode({**params, 'resultType': 'json'})}"
    for attempt in range(3):
        time.sleep(0.3 + attempt * 2)  # 짧은 시간에 많이 부르면 거절됨
        try:
            with urllib.request.urlopen(url, timeout=20) as res:
                result = json.load(res)["results"]
        except Exception as e:
            error = type(e).__name__
            continue
        code = result["common"]["errorCode"]
        if code == "0":
            return result.get("juso") or []
        error = f"{code} {result['common'].get('errorMessage')}"
        if code not in ("E0007", "-999"):
            break
    raise RuntimeError(error)


def find_coord(road, search_key, coord_key, call=juso_call):
    squash = lambda s: re.sub(r"\s", "", s)
    found = call("addrLinkApi.do", {"confmKey": search_key, "keyword": road,
                                    "currentPage": 1, "countPerPage": 10})
    for j in found:
        if squash(j.get("roadAddrPart1", "")) != squash(road):
            continue
        keys = ("admCd", "rnMgtSn", "udrtYn", "buldMnnm", "buldSlno")
        point = call("addrCoordApi.do", {"confmKey": coord_key, **{k: j[k] for k in keys}})
        if point and point[0].get("entX") and point[0].get("entY"):
            return utmk_to_wgs84(float(point[0]["entX"]), float(point[0]["entY"]))
    return None


def add_coords(academies, search_key, coord_key, call=juso_call):
    """좌표를 못 구해도 수집은 계속합니다(사이트가 네이버 조회로 대신함)."""
    if not search_key or not coord_key:
        print("좌표 승인키가 없어 좌표 없이 저장합니다.")
        return 0
    cache, errors = {}, 0
    for a in academies:
        road = road_of(a["addr"])
        if road not in cache:
            if errors >= 5:
                cache[road] = None
            else:
                try:
                    cache[road], errors = find_coord(road, search_key, coord_key, call), 0
                except Exception as e:
                    errors += 1
                    cache[road] = None
                    print(f"좌표 조회 실패: {e}")
        if cache[road]:
            a["lat"], a["lng"] = cache[road]
    done = sum("lat" in a for a in academies)
    print(f"좌표 확보 {done}/{len(academies)}곳")
    return done


if __name__ == "__main__":
    key = os.environ.get("NEIS_KEY", "").strip()
    if not key:
        sys.exit("NEIS_KEY 비밀값이 없습니다. 저장소 Settings에서 등록하세요.")
    result = collect(fetch_all(key))
    if not result:
        sys.exit("분당구 학원이 한 곳도 없습니다. API 응답 형식을 확인해야 합니다.")
    add_coords(result, os.environ.get("JUSO_SEARCH_KEY", "").strip(), os.environ.get("JUSO_COORD_KEY", "").strip())
    today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).date().isoformat()
    os.makedirs("_site", exist_ok=True)
    with open("_site/data.json", "w", encoding="utf-8") as f:
        json.dump({"updated": today, "academies": result}, f, ensure_ascii=False)
    print(f"분당구 {len(result)}곳 저장")
