"""城市基础信息初始化：内置重点城市 + 全国地级行政区（data/cities_cn.json）。"""

import json
from pathlib import Path

from .models import City

EXTRA_FILE = Path(__file__).resolve().parent / "data" / "cities_cn.json"

DEFAULT_CITIES = [
    # 直辖市
    {"name": "北京", "code": "110000", "province": "北京市", "latitude": 39.9042, "longitude": 116.4074, "baseline_aqi": 88},
    {"name": "上海", "code": "310000", "province": "上海市", "latitude": 31.2304, "longitude": 121.4737, "baseline_aqi": 68},
    {"name": "天津", "code": "120000", "province": "天津市", "latitude": 39.0842, "longitude": 117.2009, "baseline_aqi": 90},
    {"name": "重庆", "code": "500000", "province": "重庆市", "latitude": 29.5630, "longitude": 106.5516, "baseline_aqi": 78},
    # 省会 / 自治区首府
    {"name": "石家庄", "code": "130100", "province": "河北省", "latitude": 38.0428, "longitude": 114.5149, "baseline_aqi": 104},
    {"name": "太原", "code": "140100", "province": "山西省", "latitude": 37.8706, "longitude": 112.5489, "baseline_aqi": 96},
    {"name": "呼和浩特", "code": "150100", "province": "内蒙古自治区", "latitude": 40.8424, "longitude": 111.7500, "baseline_aqi": 84},
    {"name": "沈阳", "code": "210100", "province": "辽宁省", "latitude": 41.8057, "longitude": 123.4315, "baseline_aqi": 88},
    {"name": "长春", "code": "220100", "province": "吉林省", "latitude": 43.8171, "longitude": 125.3235, "baseline_aqi": 80},
    {"name": "哈尔滨", "code": "230100", "province": "黑龙江省", "latitude": 45.8038, "longitude": 126.5349, "baseline_aqi": 76},
    {"name": "南京", "code": "320100", "province": "江苏省", "latitude": 32.0603, "longitude": 118.7969, "baseline_aqi": 74},
    {"name": "杭州", "code": "330100", "province": "浙江省", "latitude": 30.2741, "longitude": 120.1551, "baseline_aqi": 66},
    {"name": "合肥", "code": "340100", "province": "安徽省", "latitude": 31.8206, "longitude": 117.2272, "baseline_aqi": 80},
    {"name": "福州", "code": "350100", "province": "福建省", "latitude": 26.0745, "longitude": 119.2965, "baseline_aqi": 56},
    {"name": "南昌", "code": "360100", "province": "江西省", "latitude": 28.6820, "longitude": 115.8579, "baseline_aqi": 72},
    {"name": "济南", "code": "370100", "province": "山东省", "latitude": 36.6512, "longitude": 117.1201, "baseline_aqi": 94},
    {"name": "郑州", "code": "410100", "province": "河南省", "latitude": 34.7466, "longitude": 113.6254, "baseline_aqi": 100},
    {"name": "武汉", "code": "420100", "province": "湖北省", "latitude": 30.5928, "longitude": 114.3055, "baseline_aqi": 78},
    {"name": "长沙", "code": "430100", "province": "湖南省", "latitude": 28.2282, "longitude": 112.9388, "baseline_aqi": 74},
    {"name": "广州", "code": "440100", "province": "广东省", "latitude": 23.1291, "longitude": 113.2644, "baseline_aqi": 58},
    {"name": "南宁", "code": "450100", "province": "广西壮族自治区", "latitude": 22.8170, "longitude": 108.3665, "baseline_aqi": 54},
    {"name": "海口", "code": "460100", "province": "海南省", "latitude": 20.0440, "longitude": 110.1999, "baseline_aqi": 40},
    {"name": "成都", "code": "510100", "province": "四川省", "latitude": 30.5728, "longitude": 104.0668, "baseline_aqi": 92},
    {"name": "贵阳", "code": "520100", "province": "贵州省", "latitude": 26.6470, "longitude": 106.6302, "baseline_aqi": 50},
    {"name": "昆明", "code": "530100", "province": "云南省", "latitude": 25.0389, "longitude": 102.7183, "baseline_aqi": 46},
    {"name": "拉萨", "code": "540100", "province": "西藏自治区", "latitude": 29.6520, "longitude": 91.1721, "baseline_aqi": 32},
    {"name": "西安", "code": "610100", "province": "陕西省", "latitude": 34.3416, "longitude": 108.9398, "baseline_aqi": 98},
    {"name": "兰州", "code": "620100", "province": "甘肃省", "latitude": 36.0611, "longitude": 103.8343, "baseline_aqi": 86},
    {"name": "西宁", "code": "630100", "province": "青海省", "latitude": 36.6171, "longitude": 101.7782, "baseline_aqi": 62},
    {"name": "银川", "code": "640100", "province": "宁夏回族自治区", "latitude": 38.4872, "longitude": 106.2309, "baseline_aqi": 78},
    {"name": "乌鲁木齐", "code": "650100", "province": "新疆维吾尔自治区", "latitude": 43.8256, "longitude": 87.6168, "baseline_aqi": 82},
    # 计划单列市与重点城市
    {"name": "深圳", "code": "440300", "province": "广东省", "latitude": 22.5431, "longitude": 114.0579, "baseline_aqi": 48},
    {"name": "青岛", "code": "370200", "province": "山东省", "latitude": 36.0671, "longitude": 120.3826, "baseline_aqi": 70},
    {"name": "大连", "code": "210200", "province": "辽宁省", "latitude": 38.9140, "longitude": 121.6147, "baseline_aqi": 62},
    {"name": "宁波", "code": "330200", "province": "浙江省", "latitude": 29.8683, "longitude": 121.5440, "baseline_aqi": 60},
    {"name": "厦门", "code": "350200", "province": "福建省", "latitude": 24.4798, "longitude": 118.0894, "baseline_aqi": 44},
    {"name": "苏州", "code": "320500", "province": "江苏省", "latitude": 31.2989, "longitude": 120.5853, "baseline_aqi": 66},
    {"name": "无锡", "code": "320200", "province": "江苏省", "latitude": 31.4912, "longitude": 120.3119, "baseline_aqi": 68},
    {"name": "常州", "code": "320400", "province": "江苏省", "latitude": 31.8107, "longitude": 119.9741, "baseline_aqi": 70},
    {"name": "徐州", "code": "320300", "province": "江苏省", "latitude": 34.2044, "longitude": 117.2858, "baseline_aqi": 92},
    {"name": "温州", "code": "330300", "province": "浙江省", "latitude": 27.9938, "longitude": 120.6994, "baseline_aqi": 56},
    {"name": "泉州", "code": "350500", "province": "福建省", "latitude": 24.8741, "longitude": 118.6757, "baseline_aqi": 48},
    {"name": "佛山", "code": "440600", "province": "广东省", "latitude": 23.0219, "longitude": 113.1214, "baseline_aqi": 56},
    {"name": "东莞", "code": "441900", "province": "广东省", "latitude": 23.0207, "longitude": 113.7518, "baseline_aqi": 54},
    {"name": "珠海", "code": "440400", "province": "广东省", "latitude": 22.2707, "longitude": 113.5767, "baseline_aqi": 42},
    {"name": "烟台", "code": "370600", "province": "山东省", "latitude": 37.4638, "longitude": 121.4479, "baseline_aqi": 66},
    {"name": "洛阳", "code": "410300", "province": "河南省", "latitude": 34.6197, "longitude": 112.4540, "baseline_aqi": 96},
    {"name": "唐山", "code": "130200", "province": "河北省", "latitude": 39.6305, "longitude": 118.1802, "baseline_aqi": 108},
]


def _load_extra_cities() -> list[dict]:
    """读取全国地级行政区清单（名称去掉“市/地区”后缀，统一显示风格）。"""
    if not EXTRA_FILE.exists():
        return []
    with EXTRA_FILE.open(encoding="utf-8") as fh:
        rows = json.load(fh)
    cities = []
    seen = {item["name"] for item in DEFAULT_CITIES}
    for row in rows:
        name = row["name"]
        for suffix in ("市", "地区"):
            if name.endswith(suffix):
                name = name[: -len(suffix)]
                break
        if name in seen:
            continue
        seen.add(name)
        cities.append({
            "name": name,
            "code": row["code"],
            "province": row.get("province", ""),
            "latitude": row["lat"],
            "longitude": row["lon"],
            "baseline_aqi": 80.0,
        })
    return cities


def all_cities() -> list[dict]:
    return DEFAULT_CITIES + _load_extra_cities()


def ensure_cities() -> int:
    """写入默认城市与全国地级市，已存在则跳过，返回新增数量。"""
    created = 0
    # 手动接入的同名城市使用坐标编码，保留其现有监测记录。
    existing = set(City.objects.values_list("name", flat=True))
    for item in all_cities():
        if item["name"] in existing:
            continue
        _, is_created = City.objects.get_or_create(code=item["code"], defaults=item)
        created += int(is_created)
    return created
