# -*- coding: utf-8 -*-
import subprocess
F = "DejaVu Sans"
E = {  # id: (tên, cụm, GĐ2)
 "user": ("Người dùng", "a", 0), "sess": ("Phiên đăng nhập", "a", 0),
 "brand": ("Hãng", "c", 0), "prod": ("Sản phẩm", "c", 0), "asp": ("Khía cạnh", "n", 0), "rev": ("Đánh giá", "c", 0),
 "cart": ("Dòng giỏ hàng", "s", 0), "ord": ("Đơn hàng", "s", 0), "oi": ("Dòng đơn hàng", "s", 0), "pay": ("Thanh toán", "s", 0), "hist": ("Lịch sử trạng thái đơn", "s", 0),
 "mv": ("Phiên bản mô hình", "n", 0), "run": ("Lượt chạy batch", "n", 0), "res": ("Kết quả phân tích", "n", 0), "lab": ("Nhãn khía cạnh", "n", 0),
 "prior": ("Tham số làm mịn", "n", 0), "sum": ("Thống kê khía cạnh\ncủa sản phẩm", "n", 0),
 "inv": ("Biến động tồn kho", "c", 0), "fb": ("Phản hồi khía cạnh\ncủa người viết", "n", 0),
 "met": ("Chỉ số theo dõi\nmô hình", "n", 0), "sched": ("Lịch chạy batch", "n", 0),
 "tick": ("Yêu cầu hỗ trợ", "c", 1), "lrev": ("Rà soát nhãn", "n", 1),
}
ONE, ZONE, MANY0, MANY1 = "teetee", "teeodot", "crowodot", "crowtee"
R = [  # (cha, con, nhãn, đầu cha, đầu con)
 ("user", "sess", "mở", ONE, MANY0), ("user", "ord", "đặt", ONE, MANY0), ("user", "cart", "có", ONE, MANY0),
 ("prod", "cart", "nằm trong", ONE, MANY0), ("brand", "prod", "sản xuất", ONE, MANY0),
 ("ord", "oi", "gồm", ONE, MANY1), ("prod", "oi", "được bán qua", ONE, MANY0), ("ord", "pay", "được trả qua", ONE, MANY0),
 ("ord", "hist", "ghi lại", ONE, MANY1), ("oi", "rev", "được đánh giá", ZONE, ZONE), ("prod", "rev", "nhận", ONE, MANY0),
 ("mv", "run", "dùng trong", ONE, MANY0), ("run", "res", "sinh ra", ONE, MANY0), ("rev", "res", "được phân tích", ONE, MANY0),
 ("res", "lab", "gồm", ONE, MANY0), ("asp", "lab", "phân loại", ONE, MANY0), ("asp", "prior", "có", ONE, ZONE),
 ("run", "sum", "tổng hợp", ONE, MANY0), ("prod", "sum", "có", ONE, MANY0), ("asp", "sum", "theo", ONE, MANY0),
 ("user", "tick", "gửi", ONE, MANY0), ("ord", "tick", "liên quan", ZONE, MANY0), ("res", "lrev", "được rà soát", ONE, MANY0),
 ("prod", "inv", "ghi nhận", ONE, MANY0), ("ord", "inv", "gây ra", ZONE, MANY0),
 ("run", "met", "đo bằng", ONE, MANY0), ("user", "sched", "đặt", ZONE, MANY0),
 ("rev", "fb", "được người viết sửa", ONE, MANY0), ("asp", "fb", "theo", ONE, MANY0),
]
CL = {"a": "Tài khoản", "c": "Danh mục và đánh giá", "s": "Mua bán", "n": "Phân tích"}
L = [f'digraph G {{ graph [rankdir=LR, fontname="{F}", fontsize=16, labelloc=t, label=<<B>Lược đồ thực thể - mối liên kết mức khái niệm</B>>, nodesep=0.45, ranksep=1.0, splines=spline, pad=0.3];',
     f'node [shape=box, style="rounded,filled", fontname="{F}", fontsize=12, margin="0.18,0.08"]; edge [fontname="{F}", fontsize=10, fontcolor="#3E4A5C", color="#3A3A3A", dir=both, arrowsize=0.9];']
for c, title in CL.items():
    L.append(f'subgraph cluster_{c} {{ label="{title}"; fontsize=12; fontcolor="#6B7685"; style="rounded,dashed"; color="#B8C2CF";')
    for k, (n, cc, g) in E.items():
        if cc == c:
            fill, bd = ("#F6F6F4", "#8A8984") if g else ("#EAF2FB", "#1F5FAE")
            L.append(f'"{k}" [label="{n}", fillcolor="{fill}", color="{bd}"{", fontcolor=\"#6B7685\"" if g else ""}];')
    L.append("}")
for a, b, lab, ta, hb in R:
    L.append(f'"{a}" -> "{b}" [label=" {lab} ", arrowtail={ta}, arrowhead={hb}];')
L.append("}")
open("CSDL01_khai_niem.dot", "w").write("\n".join(L))
subprocess.run(["dot", "-Tpng", "-Gdpi=170", "CSDL01_khai_niem.dot", "-o", "CSDL01_khai_niem.png"], check=True)
print("ok")
