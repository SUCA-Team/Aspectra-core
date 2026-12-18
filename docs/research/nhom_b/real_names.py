"""Nhận diện bình luận nhắc tên hãng hoặc tên máy điện thoại có thật."""
import re, unicodedata
BRANDS = r"samsung|galaxy|iphone|ipad|apple|oppo|vivo|realme|xiaomi|redmi|poco|huawei|nokia|vsmart|bphone|asus|sony|lg|honor|itel|masstel|mobell|motorola|htc|blackberry|lenovo|meizu|oneplus|zte"
SHORT = (r"ss|sam|ip(?!\s?6[5-8](?!\d))|ios|xr|xs|mi\s?\d{1,2}"
         r"|ip\s?(?!6[5-8](?!\d))\d{1,2}(?:s|\s?plus|\s?pro)?"  # ip7, ip7 plus, ip 11 pro; bỏ IP65-IP68 (chuẩn kháng nước)
         r"|(?:ss|sam)\s?[a-z]\d{1,3}(?:s|e|\+)?")          # ssa50, sam j7
MODEL = (r"(?:a|j|m|s|y|f|k|v|c|x|z|r)\d{1,3}(?:s|e|\+)?"     # a51, j7, y19, f11, s10e (không có khoảng trắng)
         r"|note\s?\d{1,2}s?|reno\s?\d?|joy\s?\d|live\s?\d|active\s?\d|star\s?\d"
         r"|\d{1,2}\s?(?:plus|pro\s?max|promax|pro)")
RX = {
 "brand": re.compile(rf"(?<![\w])(?:{BRANDS})(?!\w)"),
 "short": re.compile(rf"(?<![\w])(?:{SHORT})(?!\w)"),
 "model": re.compile(rf"(?<![\w])(?:{MODEL})(?![\w])"),
}
def norm(t):
    return unicodedata.normalize("NFC", str(t)).lower()
def real_name_hits(text):
    t = norm(text)
    return {k: r.findall(t) for k, r in RX.items() if r.search(t)}
def mentions_real_name(text):
    return bool(real_name_hits(text))
