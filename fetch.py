"""나이스 학원교습소정보 API에서 분당구 학원만 모아 _site/data.json 으로 저장합니다."""
import csv, datetime, glob, io, json, math, os, re, sys, time, urllib.parse, urllib.request, zipfile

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


def clean_tel(t):
    """'null' 같은 글자가 전화번호로 들어오는 경우를 빈 값으로 처리합니다."""
    t = (t or "").strip()
    return "" if re.fullmatch(r"(?i)null|none|nan|undefined|-+|0+", t) else t


def collect(rows):
    academies = {}
    diag = {"rows": 0, "flag": {}, "fee_text": 0, "flag_y_and_text": 0, "tel": 0}
    if rows:
        print(f"[진단] 나이스 응답 항목 이름: {sorted(rows[0].keys())}")
    for r in rows:
        v = lambda k: str(r.get(k) or "").strip()
        addr = f"{v('FA_RDNMA')} {v('FA_RDNDA')}".strip()
        if "분당구" not in addr or any(w in v("REG_STTUS_NM") for w in ("폐원", "폐소", "휴원", "휴소", "말소")):
            continue
        a = academies.setdefault(v("ACA_ASNUM") or v("ACA_NM") + addr, {
            "name": v("ACA_NM"), "addr": addr, "field": v("REALM_SC_NM"), "courses": [], "fees": [], "tel": ""})
        if not a["tel"]:  # 전화번호 항목 이름은 확인되지 않아 후보를 모두 살핍니다
            a["tel"] = next((v(k) for k in r if "TEL" in k.upper() and clean_tel(v(k))), "")
            diag["tel"] += bool(a["tel"])
        course = v("LE_CRSE_NM") or v("LE_CRSE_LIST_NM")
        if course and course not in a["courses"]:
            a["courses"].append(course)
        fee = v("PSNBY_THCC_CNTNT")
        flag = v("THCC_OTHBC_YN") or "(빈값)"
        diag["rows"] += 1
        # 확인용: 교습비가 실제로 어떤 항목에 들어오는지 보려고 몇 건의 원본 행을 로그에 남깁니다(공개 데이터)
        if diag.setdefault("raw", 0) < 4 and ("짱솔" in v("ACA_NM") or (flag != "Y" and diag["raw"] < 2)):
            diag["raw"] += 1
            print(f"[원본행] {json.dumps({k: str(x)[:60] for k, x in r.items() if str(x).strip()}, ensure_ascii=False)}")
        diag["flag"][flag] = diag["flag"].get(flag, 0) + 1
        diag["fee_text"] += bool(fee)
        diag["flag_y_and_text"] += bool(fee and flag == "Y")
        if v("THCC_OTHBC_YN") == "Y" and fee and fee not in a["fees"]:
            a["fees"].append(fee)
    print(f"[진단] 분당구 운영 행 {diag['rows']}건 · 교습비공개여부 분포 {diag['flag']} · "
          f"교습비 내용이 있는 행 {diag['fee_text']}건 · 공개(Y)이면서 내용 있는 행 {diag['flag_y_and_text']}건 · "
          f"교습비 표시 학원 {sum(1 for a in academies.values() if a['fees'])}/{len(academies)}곳 · "
          f"전화번호 있는 학원 {sum(1 for a in academies.values() if a['tel'])}/{len(academies)}곳")
    return sorted(
        ({"name": a["name"], "addr": a["addr"], "field": a["field"],
          "course": ", ".join(a["courses"]), "fee": ", ".join(a["fees"]),
          **({"tel": a["tel"]} if a["tel"] else {})} for a in academies.values()),
        key=lambda x: x["name"])


DOJO_URL = "https://file.localdata.go.kr/file/download/martial_arts_dojo/info?orgCode=3780000"  # 성남시
DOJO_REFERER = "https://file.localdata.go.kr/file/martial_arts_dojo/info"
DOJO_FIELD = "체육도장(구청 신고)"


def tm_to_wgs84(x, y):
    """중부원점TM(EPSG:5174, Bessel)을 위도·경도(WGS84)로 바꿉니다."""
    a, f = 6377397.155, 1 / 299.1528128
    lat0, lon0, k0, fe, fn = math.radians(38), math.radians(127.0028902777778), 1.0, 200000.0, 500000.0
    e2 = f * (2 - f)
    ep2 = e2 / (1 - e2)
    c0 = 1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256

    def arc(p):
        return a * (c0 * p
                    - (3 * e2 / 8 + 3 * e2 ** 2 / 32 + 45 * e2 ** 3 / 1024) * math.sin(2 * p)
                    + (15 * e2 ** 2 / 256 + 45 * e2 ** 3 / 1024) * math.sin(4 * p)
                    - (35 * e2 ** 3 / 3072) * math.sin(6 * p))

    mu = (arc(lat0) + (y - fn) / k0) / (a * c0)
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    p1 = (mu + (3 * e1 / 2 - 27 * e1 ** 3 / 32) * math.sin(2 * mu)
          + (21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32) * math.sin(4 * mu)
          + (151 * e1 ** 3 / 96) * math.sin(6 * mu))
    t, c = math.tan(p1) ** 2, ep2 * math.cos(p1) ** 2
    n = a / math.sqrt(1 - e2 * math.sin(p1) ** 2)
    r = a * (1 - e2) / (1 - e2 * math.sin(p1) ** 2) ** 1.5
    d = (x - fe) / (n * k0)
    lat = p1 - (n * math.tan(p1) / r) * (d ** 2 / 2
          - (5 + 3 * t + 10 * c - 4 * c ** 2 - 9 * ep2) * d ** 4 / 24
          + (61 + 90 * t + 298 * c + 45 * t ** 2 - 252 * ep2 - 3 * c ** 2) * d ** 6 / 720)
    lon = lon0 + (d - (1 + 2 * t + c) * d ** 3 / 6
          + (5 - 2 * c + 28 * t - 3 * c ** 2 + 8 * ep2 + 24 * t ** 2) * d ** 5 / 120) / math.cos(p1)
    # 베셀 → WGS84 (7변수 변환)
    h = 0.0
    nn = a / math.sqrt(1 - e2 * math.sin(lat) ** 2)
    X = (nn + h) * math.cos(lat) * math.cos(lon)
    Y = (nn + h) * math.cos(lat) * math.sin(lon)
    Z = (nn * (1 - e2) + h) * math.sin(lat)
    dx, dy, dz = -115.80, 474.99, 674.11
    rx, ry, rz = (math.radians(v / 3600) for v in (1.16, -2.31, -1.63))
    s_ = 6.43e-6
    X2 = dx + (1 + s_) * (X - rz * Y + ry * Z)
    Y2 = dy + (1 + s_) * (rz * X + Y - rx * Z)
    Z2 = dz + (1 + s_) * (-ry * X + rx * Y + Z)
    aw, fw = 6378137.0, 1 / 298.257223563
    ew = fw * (2 - fw)
    lon2 = math.atan2(Y2, X2)
    p = math.hypot(X2, Y2)
    lat2 = math.atan2(Z2, p * (1 - ew))
    for _ in range(6):
        nw = aw / math.sqrt(1 - ew * math.sin(lat2) ** 2)
        lat2 = math.atan2(Z2 + ew * nw * math.sin(lat2), p)
    return round(math.degrees(lat2), 6), round(math.degrees(lon2), 6)


def fetch_dojo_text(opener=urllib.request.urlopen):
    req = urllib.request.Request(DOJO_URL, headers={"Referer": DOJO_REFERER, "User-Agent": "Mozilla/5.0"})
    with opener(req, timeout=60) as res:
        raw = res.read()
    for enc in ("cp949", "utf-8-sig"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("체육도장 파일의 글자 인코딩을 읽지 못했습니다.")


def collect_dojos(text):
    """성남시 체육도장업 파일에서 분당구 영업 중인 곳만 골라 학원과 같은 모양으로 만듭니다."""
    rd = csv.DictReader(io.StringIO(text))
    cols = [(c or "").strip() for c in (rd.fieldnames or [])]
    print(f"[체육도장] 열 이름: {cols}")
    norm = lambda k: re.sub(r"\s", "", k or "").lower()

    def pick(row, *names):
        m = {norm(k): v for k, v in row.items()}
        for n in names:
            v = (m.get(norm(n)) or "").strip()
            if v:
                return v
        return ""

    out, seen, total, active, no_xy = [], set(), 0, 0, 0
    for row in rd:
        total += 1
        status = pick(row, "영업상태명")
        road = pick(row, "도로명전체주소", "도로명주소")
        jibun = pick(row, "소재지전체주소", "지번주소")
        addr = road or jibun
        if not status.startswith("영업") or "분당구" not in addr:
            continue
        active += 1
        name = pick(row, "사업장명")
        if not name or (name, addr) in seen:
            continue
        seen.add((name, addr))
        item = {"name": name, "addr": addr, "field": DOJO_FIELD,
                "course": pick(row, "업태구분명", "세부업태명", "종목"), "fee": ""}
        tel = clean_tel(pick(row, "소재지전화", "소재지전화번호", "전화번호", "전화"))
        if tel:
            item["tel"] = tel
        try:
            x, y = float(pick(row, "좌표정보(X)", "좌표정보(x)")), float(pick(row, "좌표정보(Y)", "좌표정보(y)"))
            lat, lng = tm_to_wgs84(x, y)
            if 37.2 < lat < 37.5 and 127.0 < lng < 127.3:  # 성남 분당 범위 안일 때만 사용
                item["lat"], item["lng"] = lat, lng
            else:
                no_xy += 1
        except ValueError:
            no_xy += 1
        out.append(item)
    print(f"[체육도장] 전체 {total}행 · 분당구 영업 중 {active}행 · 저장 {len(out)}곳 · 좌표 없음 {no_xy}곳")
    return out


JUSO = "https://business.juso.go.kr/addrlink/"
ROAD = re.compile(r"^.*?분당구\s+[가-힣0-9·.]+(?:로|길)(?:\s*\d+번?[가-힣]?길)?\s+(?:지하\s*)?\d+(?:-\d+)?")


def road_of(addr):
    m = ROAD.match(addr)
    return m.group(0) if m else re.split(r"[,(]", addr)[0].strip()


def _norm(t):
    return re.sub(r"\s", "", t or "")


FEE_PK = "3044325"  # 공공데이터포털 '경기도교육청_경기도 학원 정보'
FEE_UDDI = "uddi:368d931c-dc39-4acd-8cc1-f89e7d2b07b9"
FEE_URL = ("https://www.data.go.kr/tcs/dss/selectFileDataDownload.do?"
           f"publicDataPk={FEE_PK}&publicDataDetailPk={FEE_UDDI}&fileDetailSn=1")  # 주소 형식은 시험하지 못했습니다


def parse_fee_file(raw):
    """경기도교육청 학원 정보(엑셀 또는 엑셀이 든 zip)에서 분당구 학원의 과정별 교습비를 뽑습니다."""
    import openpyxl  # 설치되어 있지 않으면 호출한 쪽에서 처리합니다
    z = zipfile.ZipFile(io.BytesIO(raw))
    if "[Content_Types].xml" not in z.namelist():  # zip 안의 엑셀
        name = next(n for n in z.namelist() if n.lower().endswith(".xlsx"))
        raw = z.read(name)
    wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True)
    ws = wb["성남"] if "성남" in wb.sheetnames else wb[next(n for n in wb.sheetnames if "성남" in n)]
    header, asof, groups = None, "", {}
    for n, row in enumerate(ws.iter_rows(values_only=True)):
        if header is None:
            m = re.search(r"(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.?\s*기준", str(row[0] or ""))
            if m and not asof:
                asof = f"{int(m[1]):04d}-{int(m[2]):02d}-{int(m[3]):02d}"
            if row and row[0] == "지역":
                header = {c: i for i, c in enumerate(row)}
            continue
        name, addr = row[header["학원명"]], row[header["주소"]]
        if not name or "분당구" not in (addr or ""):
            continue
        name, addr = name.strip(), addr.strip()
        g = groups.setdefault((name, addr), {"name": name, "addr": addr, "tel": "", "fees": []})
        tel = clean_tel(row[header["전화번호"]] or "")
        if tel and not g["tel"]:
            g["tel"] = tel
        total = sum(v for v in (row[header[c]] for c in ("교습비", "모의고사비", "재료비", "급식비", "기숙사비", "차량비", "피복비"))
                    if isinstance(v, (int, float)))
        course = (row[header["교습과목(반)"]] or "").replace(",", " ").replace(":", " ").strip()
        period = (row[header["교습기간"]] or "").strip()
        period = "" if period == "1개월0일" else re.sub(r"^0개월", "", period)
        label = f"{course} ({period})" if period else course
        if course and total > 0 and (label, int(total)) not in g["fees"]:
            g["fees"].append((label, int(total)))
    items = [{"name": g["name"], "addr": g["addr"], **({"tel": g["tel"]} if g["tel"] else {}),
              "fee": ", ".join(f"{c}:{w}" for c, w in g["fees"])} for g in groups.values() if g["fees"]]
    return {"asof": asof or "기준일 미상", "items": items}


def load_fees(path="fees.json"):
    """교습비 자료를 ①포털에서 직접 받기 ②저장소 data 폴더의 파일 ③저장해 둔 fees.json 순서로 구합니다."""
    try:
        req = urllib.request.Request(FEE_URL, headers={"User-Agent": "Mozilla/5.0", "Referer": f"https://www.data.go.kr/data/{FEE_PK}/fileData.do"})
        with urllib.request.urlopen(req, timeout=180) as res:
            raw = res.read()
            print(f"[교습비] 포털 내려받기 응답: {len(raw):,}바이트 · {res.headers.get('Content-Type')}")
        if not raw.startswith(b"PK"):
            raise ValueError("엑셀이 아닌 응답: " + raw[:100].decode("utf-8", "replace").replace("\n", " "))
        fees = parse_fee_file(raw)
        if fees["items"]:
            print(f"[교습비] 자료 출처: 포털에서 직접 받음 ({fees['asof']} 기준)")
            return fees
    except Exception as e:
        print(f"[교습비] 포털 내려받기 실패: {type(e).__name__} {e}")
    local = sorted(glob.glob("data/*.zip") + glob.glob("data/*.xlsx"))
    if local:
        try:
            with open(local[-1], "rb") as f:
                fees = parse_fee_file(f.read())
            if fees["items"]:
                print(f"[교습비] 자료 출처: 저장소 {local[-1]} ({fees['asof']} 기준)")
                return fees
        except Exception as e:
            print(f"[교습비] {local[-1]} 를 읽지 못했습니다: {type(e).__name__} {e}")
    try:
        with open(path, encoding="utf-8") as f:
            fees = json.load(f)
        print(f"[교습비] 자료 출처: 저장된 {path} ({fees['asof']} 기준)")
        return fees
    except Exception as e:
        print(f"[교습비] {path} 를 읽지 못했습니다: {type(e).__name__} {e}")
        return None


def merge_fees(result, fees):
    """경기도교육청 학원 정보의 과정별 교습비·전화번호를 같은 학원에 붙입니다."""
    if not fees:
        return None
    by_full = {(_norm(i["name"]), _norm(i["addr"])): i for i in fees["items"]}
    by_road = {}
    for i in fees["items"]:
        by_road.setdefault((_norm(i["name"]), _norm(road_of(i["addr"]))), []).append(i)
    used, hit, tel_filled, academies = set(), 0, 0, 0
    for a in result:
        if a.get("field", "").startswith("체육도장"):
            continue
        academies += 1
        i = by_full.get((_norm(a["name"]), _norm(a["addr"])))
        if not i:
            c = by_road.get((_norm(a["name"]), _norm(road_of(a["addr"]))), [])
            i = c[0] if len(c) == 1 else None  # 같은 건물에 같은 이름이 여럿이면 잘못 붙이지 않습니다
        if not i:
            continue
        hit += 1
        used.add(id(i))
        a["fee"] = i["fee"]
        if i.get("tel") and not a.get("tel"):
            a["tel"] = i["tel"]
            tel_filled += 1
    print(f"[교습비] 기준 {fees['asof']} · 학원 {academies}곳 중 {hit}곳에 교습비를 붙였습니다 "
          f"(전화번호 보충 {tel_filled}곳) · 교습비 파일에만 있는 학원 {len(fees['items']) - len(used)}곳")
    return fees["asof"]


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
        if "lat" in a:
            continue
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
    try:  # 체육도장 파일을 못 받아도 학원 데이터는 그대로 저장합니다
        dojos = collect_dojos(fetch_dojo_text())
        if not dojos:
            print("[체육도장] 분당구 체육도장이 한 곳도 없습니다. 파일 형식을 확인해야 합니다.")
        result = sorted(result + dojos, key=lambda x: x["name"])
    except Exception as e:
        print(f"[체육도장] 가져오지 못했습니다: {type(e).__name__} {e}")
    fee_date = merge_fees(result, load_fees())
    add_coords(result, os.environ.get("JUSO_SEARCH_KEY", "").strip(), os.environ.get("JUSO_COORD_KEY", "").strip())
    today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).date().isoformat()
    os.makedirs("_site", exist_ok=True)
    with open("_site/data.json", "w", encoding="utf-8") as f:
        json.dump({"updated": today, **({"fee_date": fee_date} if fee_date else {}), "academies": result}, f, ensure_ascii=False)
    print(f"분당구 {len(result)}곳 저장(학원 + 체육도장)")
