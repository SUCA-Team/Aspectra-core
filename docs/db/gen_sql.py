import sys; sys.path.insert(0, '.')
from schema_spec import ENUMS, T, BY
out = ["-- Lược đồ CSDL Aspectra, sinh từ schema_spec.py. PostgreSQL 16.", "BEGIN;"]
for n, v in ENUMS.items():
    out.append(f"CREATE TYPE {n} AS ENUM ({', '.join(repr(x) for x in v)});")
order = ["users", "brands", "aspects", "products", "auth_sessions", "user_preference_aspects", "audit_logs",
         "cart_items", "orders", "inventory_movements", "order_items", "reviews", "support_tickets", "payments", "order_status_history",
         "model_versions", "analysis_runs", "batch_schedule", "aspect_priors", "analysis_results", "aspect_sentiments",
         "product_aspect_summary", "label_reviews", "review_aspect_feedback", "run_metrics"]
assert sorted(order) == sorted(BY)
for n in order:
    t = BY[n]; lines = []
    pk = t["pk"] or [c[0] for c in t["cols"] if "P" in c[2]]
    for c, ty, fl, ref in t["cols"]:
        s = f"  {c} {ty}"
        if "N" in fl and "IDENTITY" not in ty and c not in pk: s += " NOT NULL"
        if "U" in fl and "P" not in fl: s += " UNIQUE"
        if ref:
            rt, rc = ref.split("."); s += f" REFERENCES {rt} ({rc})"
            if n in ("auth_sessions", "cart_items", "user_preference_aspects"): s += " ON DELETE CASCADE"
        lines.append(s)
    lines.append(f"  PRIMARY KEY ({', '.join(pk)})")
    for u in t["uniques"]: lines.append(f"  UNIQUE ({', '.join(u)})")
    for ch in t["checks"]: lines.append(f"  CHECK ({ch})")
    for cols, rt, rcols in t["fks"]:
        lines.append(f"  FOREIGN KEY ({', '.join(cols)}) REFERENCES {rt} ({', '.join(rcols)})")
    out.append(f"CREATE TABLE {n} (\n" + ",\n".join(lines) + "\n);")
    for k, ix in enumerate(t["indexes"]):
        if ix.startswith("UNIQUE"):
            body = ix[len("UNIQUE "):]
            cols, where = body.split(" WHERE ")
            out.append(f"CREATE UNIQUE INDEX {n}_uq{k} ON {n} {cols} WHERE {where};")
        elif ix.startswith("USING"):
            out.append(f"CREATE INDEX {n}_ix{k} ON {n} {ix};")
        else:
            out.append(f"CREATE INDEX {n}_ix{k} ON {n} {ix};")
    if t.get("extra_sql"):
        out.append(t["extra_sql"])
# FK reviews.order_item_id -> order_items is the composite one; order_items created before reviews
out.append("COMMIT;")
open("schema.sql", "w").write("\n".join(out) + "\n")
print("tables", len(order))
