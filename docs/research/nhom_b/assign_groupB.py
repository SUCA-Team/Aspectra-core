"""Gán bình luận UIT-ViSFD vào sản phẩm Nhóm B (mục 5.2.6 của báo cáo).

Quy tắc:
1. Tập cần gán: mọi bình luận của Train, Dev, Test không thuộc Nhóm A.
2. Bỏ bình luận nhắc tên hãng hoặc tên máy điện thoại có thật (real_names.py):
   sản phẩm Nhóm B mang tên giả nên các bình luận này sẽ lộ là dữ liệu ghép.
   Chúng vẫn dùng để huấn luyện mô hình, chỉ không gắn vào sản phẩm nào.
3. Phần còn lại: u = sha256("261:" + source_ref) quy về [0, 1), chọn sản phẩm theo
   review_weight. Gán riêng từng bình luận nên đổi một bình luận giữa Nhóm A và
   Nhóm B không làm các bình luận khác đổi chỗ.
Không dùng nhãn cảm xúc, số sao hay đầu ra mô hình.

Chạy: python3 assign_groupB.py <thư mục chứa Train.csv, Dev.csv, Test.csv> <groupA_auto.csv>
Kết quả: review_assignment.csv (source_ref, product_key, data_group) gồm cả Nhóm A,
         excluded_real_names.csv (các bình luận bị bỏ và lý do).
"""
import csv, hashlib, sys, bisect
import pandas as pd
from real_names import real_name_hits

SEED = "261"

def source_ref(split, index):
    return f"{split.lower()}:{index}"

def u_of(ref):
    h = hashlib.sha256(f"{SEED}:{ref}".encode("utf-8")).digest()
    return int.from_bytes(h[:8], "big") / 2**64

def main(data_dir, groupA_path, products_path="products_groupB.csv", groupA_products="products_groupA.csv"):
    df = pd.concat([pd.read_csv(f"{data_dir}/{s}.csv").assign(split=s) for s in ("Train", "Dev", "Test")],
                   ignore_index=True)
    A = pd.read_csv(groupA_path)
    pa = pd.read_csv(groupA_products)
    a_keys = dict(zip(pa["name"], pa["product_key"]))          # mã A cố định theo products_groupA.csv
    a_map = {source_ref(s, i): a_keys[m] for s, i, m in zip(A["split"], A["index"], A["model"])}
    prods = pd.read_csv(products_path)
    keys = list(prods["product_key"]); w = list(prods["review_weight"])
    total = sum(w); cum = []; c = 0
    for x in w: c += x; cum.append(c / total)

    rows, excluded = [], []
    for s, i, text in zip(df["split"], df["index"], df["comment"]):
        ref = source_ref(s, i)
        if ref in a_map:
            rows.append((ref, a_map[ref], "A")); continue
        hits = real_name_hits(text)
        if hits:
            excluded.append((ref, ";".join(f"{k}:{'|'.join(sorted(set(v)))}" for k, v in hits.items()))); continue
        k = keys[bisect.bisect_right(cum, u_of(ref))]
        rows.append((ref, k, "B"))
    with open("review_assignment.csv", "w", newline="", encoding="utf-8") as f:
        wr = csv.writer(f); wr.writerow(["source_ref", "product_key", "data_group"]); wr.writerows(rows)
    with open("excluded_real_names.csv", "w", newline="", encoding="utf-8") as f:
        wr = csv.writer(f); wr.writerow(["source_ref", "matched"]); wr.writerows(excluded)
    nB = sum(1 for r in rows if r[2] == "B")
    print(f"tổng {len(df)}; Nhóm A {len(rows) - nB}; Nhóm B {nB}; bỏ vì nhắc tên thật {len(excluded)}")

if __name__ == "__main__":
    main(*sys.argv[1:3])
