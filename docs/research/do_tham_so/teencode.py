"""Tu dien teencode GD1 - dung bang tu tap Train, dong bang truoc khi huan luyen.
Chi thay token dung rieng (khong dinh so). Token mo ho (h, s, m, t, p, g, tr) KHONG dua vao."""
import re, unicodedata
TEENCODE = {
 "ko":"không","k":"không","kh":"không","hk":"không","hok":"không",
 "đc":"được","dc":"được","đk":"được","dk":"được",
 "đt":"điện thoại","dt":"điện thoại","sp":"sản phẩm","nv":"nhân viên",
 "mn":"mọi người","ae":"anh em","mk":"mình","mik":"mình",
 "lun":"luôn","trc":"trước","nhìu":"nhiều","cx":"cũng","ntn":"như thế nào",
 "ns":"nói","ng":"người","wa":"quá","rùi":"rồi","r":"rồi","nhưg":"nhưng",
 "nge":"nghe","chs":"chơi","nt":"nhắn tin","vs":"với","bt":"bình thường","ms":"mới",
 "tgdd":"thế giới di động","tgdđ":"thế giới di động","đmx":"điện máy xanh","dmx":"điện máy xanh",
 "ss":"samsung","ip":"iphone","wf":"wifi","fb":"facebook","oke":"ok",
}
PAT = re.compile(r'(?<![\w])(' + '|'.join(sorted(map(re.escape, TEENCODE), key=len, reverse=True)) + r')(?![\w])', re.I)
def expand(text):
    return PAT.sub(lambda m: TEENCODE[m.group(1).lower()], text)
def fix_glued_punct(text):
    # "pin.còn" -> "pin. còn" ; khong dung den so thap phan "6.3"
    return re.sub(r'([^\W\d_])([.,!?;:])(?=[^\W\d_])', r'\1\2 ', text)
if __name__ == "__main__":
    import pandas as pd, json, sys
    out = {"entries": len(TEENCODE)}
    for s in ["Train", "Dev", "Test"]:
        d = pd.read_csv(f"{sys.argv[1]}/{s}.csv")
        C = [unicodedata.normalize("NFC", str(c)) for c in d.comment]
        hit = [bool(PAT.search(c)) for c in C]
        nrep = sum(len(PAT.findall(c)) for c in C)
        glue = sum(bool(re.search(r'[^\W\d_][.,!?;:][^\W\d_]', c)) for c in C)
        out[s] = dict(n=len(C), comments_with_teencode=sum(hit), pct=round(100*sum(hit)/len(C),1), replacements=nrep,
                      glued_punct=glue, glued_pct=round(100*glue/len(C),1))
    print(json.dumps(out, ensure_ascii=False, indent=1))
    json.dump(out, open("teencode_result.json", "w"), ensure_ascii=False, indent=1)
    print(expand("đt ms mua đc 5 ngày mà ko lên wf, pin k trâu như mk nghĩ, giá 500k"))
    print(fix_glued_punct("nhanh hết pin.còn tất cả đều ok, màn 6.3 inch"))
