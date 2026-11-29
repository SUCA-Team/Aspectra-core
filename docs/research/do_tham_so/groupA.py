"""Dung lai Nhom A: 10 dong may co >=20 binh luan (theo data card cua nhom).
Quy tac: binh luan chi nhac DUNG MOT dong may, va khong co dau hieu so sanh / may cu / hoi truoc khi mua."""
import re, pandas as pd
from load import frame, ASP

TARGETS = {
 "Samsung Galaxy A51":   r"(?<!\w)(?:samsung|ss|sam)?\s*(?:galaxy\s*)?a\s?51(?![0-9])",
 "Samsung Galaxy A70":   r"(?<!\w)(?:samsung|ss|sam)?\s*(?:galaxy\s*)?a\s?70(?![0-9])",
 "Samsung Galaxy A71":   r"(?<!\w)(?:samsung|ss|sam)?\s*(?:galaxy\s*)?a\s?71(?![0-9])",
 "Samsung Galaxy A50s":  r"(?<!\w)(?:samsung|ss|sam)?\s*(?:galaxy\s*)?a\s?50\s?s(?![a-z0-9])",
 "Samsung Galaxy A50":   r"(?<!\w)(?:samsung|ss|sam)?\s*(?:galaxy\s*)?a\s?50(?!\s?s(?![a-z]))(?![0-9])",
 # J7 bi loai: kiem tay 6/6 binh luan deu nhac J7 nhu may cu de so sanh
 "_J7_EXCLUDED":    r"(?<!\w)(?:samsung|ss|sam)?\s*(?:galaxy\s*)?j\s?7(?![0-9])",
 "iPhone 7 Plus":        r"(?<!\w)(?:iphone|ip|ifone|iphon)\s?7\s?(?:plus|\+|pl|p(?![a-z]))",
 # iPhone 11 bi loai: kiem tay toan bo 18 binh luan, chi 11 dung (61%)
 "_IP11_EXCLUDED":            r"(?<!\w)(?:iphone|ip|ifone)\s?11(?![0-9])(?!\s?pro)",
 "Vsmart Joy 3":         r"(?<!\w)(?:vsmart\s*)?joy\s?3(?![0-9])",
 "Xiaomi Redmi Note 9S": r"(?<!\w)(?:xiaomi\s*|redmi\s*|mi\s*)*note\s?9\s?s(?![a-z0-9])",
}
# bat ky nhac den may nao (de kiem tra "dung mot may")
ANY_MODEL = re.compile(r"(?<!\w)(?:"
  r"(?:iphone|ip|ifone)\s?(?:x[sr]?|\d{1,2})(?:\s?(?:plus|pro|max|mini|\+))*"
  r"|(?:galaxy\s*)?[ajmsn]\d{1,3}\s?[se]?(?:\s?(?:plus|prime|pro|prim|lite))*"
  r"|note\s?\d{1,2}\s?(?:s|pro|plus|lite)?|joy\s?\d|live\s?\d|active\s?\d|star\s?\d|aris"
  r"|reno\s?\d+|f\d{1,2}|y\d{1,3}[a-z]?|v\d{1,2}[a-z]?|k\d{1,2}|redmi\s?\d+[a-z]?|mi\s?\d+"
  r"|nokia\s?\d+(?:\.\d)?|\d\.\d\s?plus|bphone|pixel\s?\d"
  r")(?![0-9])")
BRANDS = re.compile(r"(?<!\w)(oppo|vivo|realme|huawei|nokia|xiaomi|redmi|samsung|ss|iphone|apple|vsmart|asus|sony|lg|honor|bphone|itel|masstel|mobell|poco)(?![a-z])")
BRAND_OF = {"Samsung":{"samsung","ss"}, "iPhone":{"iphone","apple"}, "Vsmart":{"vsmart"}, "Xiaomi":{"xiaomi","redmi","poco"}}
COMPARE = re.compile(r"so v[ớo]i|so vs|\bthua\b|kém hơn|không bằng|ko bằng|k bằng|chẳng bằng|hơn cả|đổi từ|chuyển từ|lên đời|"
                     r"từng (?:dùng|xài|sài|mua)|trước (?:đây|giờ|h)|máy cũ|con cũ|định mua|nên mua|phân vân|hay là|hoặc|"
                     r"vs\b|so sánh|bằng con|như con|giống|kiểu như|hơn hẳn|"
                     r"bằng (?:con |máy |em )?(?:ip|iphone|j\s?\d|a\s?\d|ss|samsung|note|galaxy)")

def assign(text):
    t = str(text).lower()
    hits = [(name, m.span()) for name, pat in TARGETS.items() for m in re.finditer(pat, t)]
    names = {h[0] for h in hits}
    if "Samsung Galaxy A50s" in names: names.discard("Samsung Galaxy A50")
    if len(names) != 1: return None, "khong_hoac_nhieu_may_dich"
    name = names.pop()
    spans = [s for n,s in hits]
    # may khac khong thuoc vung da khop
    for m in ANY_MODEL.finditer(t):
        if not any(m.start() < e and s < m.end() for s,e in spans):
            return None, "nhac_may_khac"
    fam = name.split()[0]
    own = BRAND_OF.get(fam, set())
    other_brands = {b for b in BRANDS.findall(t) if b not in own}
    if other_brands: return None, "nhac_hang_khac"
    if COMPARE.search(t): return None, "ngon_ngu_so_sanh"
    if fam == "Samsung" and re.search(r"(?<!\w)oppo", t): return None, "nhac_hang_khac"
    return name, "ok"

def build():
    df = frame()
    res = df.comment.map(assign)
    df["model"] = res.map(lambda r: r[0]); df["reason"] = res.map(lambda r: r[1])
    return df

if __name__ == "__main__":
    df = build()
    print(df.reason.value_counts())
    g = df.dropna(subset=["model"]); g = g[~g.model.str.startswith("_")]
    print(g.model.value_counts())
    print("tong", len(g), "| theo split", g.split.value_counts().to_dict())
    g[["index","split","model","comment","n_star","label"]].to_csv("groupA_auto.csv", index=False)
