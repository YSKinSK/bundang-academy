"""나이스 학원교습소정보 API에서 분당구 학원만 모아 _site/data.json 으로 저장합니다."""
import datetime, json, os, sys, time, urllib.parse, urllib.request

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


if __name__ == "__main__":
    key = os.environ.get("NEIS_KEY", "").strip()
    if not key:
        sys.exit("NEIS_KEY 비밀값이 없습니다. 저장소 Settings에서 등록하세요.")
    result = collect(fetch_all(key))
    if not result:
        sys.exit("분당구 학원이 한 곳도 없습니다. API 응답 형식을 확인해야 합니다.")
    today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).date().isoformat()
    os.makedirs("_site", exist_ok=True)
    with open("_site/data.json", "w", encoding="utf-8") as f:
        json.dump({"updated": today, "academies": result}, f, ensure_ascii=False)
    print(f"분당구 {len(result)}곳 저장")
