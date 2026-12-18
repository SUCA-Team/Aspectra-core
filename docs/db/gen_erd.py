# -*- coding: utf-8 -*-
"""Sinh sơ đồ ERD ký hiệu chân quạ (crow's foot / IE) bằng Graphviz từ schema_spec.py."""
import sys, re, subprocess, html
sys.path.insert(0, '.')
from schema_spec import T, BY

FONT = "DejaVu Sans"
C = dict(head="#1F5FAE", head2="#8A8984", body="#FFFFFF", key="#FFF4D6", fk="#EAF2FB",
         line="#3A3A3A", ref="#F2F2F0", text="#14213D", mute="#7A7A7A", gd2="#F6F6F4")

def base_type(ty):
    ty = re.sub(r"\s+GENERATED ALWAYS AS IDENTITY", "", ty)
    ty = re.sub(r"\s+DEFAULT .*", "", ty)
    return ty

def fk_cols(t):
    d = {c[0]: c[3] for c in t["cols"] if c[3]}
    for cols, rt, rcols in t["fks"]:
        for c, rc in zip(cols, rcols):
            d.setdefault(c, f"{rt}.{rc}")
    return d

def uniq_cols(t):
    s = {c[0] for c in t["cols"] if "U" in c[2]}
    return s

def node(t, ref=False, only=None):
    name = t["name"]; fks = fk_cols(t); uq = uniq_cols(t)
    pk = t["pk"] or [c[0] for c in t["cols"] if "P" in c[2]]
    head = C["head2"] if t["gd2"] else C["head"]
    title = html.escape(name)
    if ref:
        rows = [f'<TR><TD COLSPAN="3" BGCOLOR="white" ALIGN="LEFT"><FONT COLOR="{C["mute"]}"><B>{title}</B></FONT></TD></TR>']
    else:
        rows = [f'<TR><TD COLSPAN="3" BGCOLOR="{head}" ALIGN="LEFT"><FONT COLOR="white"><B>{title}</B></FONT></TD></TR>']
    cols = [c for c in t["cols"] if (only is None or c[0] in only)]
    for c, ty, fl, _ in cols:
        badges = []
        if c in pk: badges.append("PK")
        if c in fks: badges.append("FK")
        if c in uq: badges.append("UK")
        bg = C["key"] if c in pk else (C["fk"] if c in fks else C["body"])
        if ref: bg = "white"
        nn = ("N" in fl) or (c in pk)
        tyt = html.escape(base_type(ty))
        tycell = f'<FONT COLOR="{C["mute"]}">{tyt}</FONT>' if nn else f'<FONT COLOR="{C["mute"]}"><I>{tyt} null</I></FONT>'
        cname = f"<B>{html.escape(c)}</B>" if c in pk else html.escape(c)
        if "G" in fl and not ref:
            bg = C["gd2"]
            cname = f'<FONT COLOR="{C["mute"]}">{cname}</FONT>'

        bd = f'<FONT POINT-SIZE="9" COLOR="#9A3412"><B>{" ".join(badges)}</B></FONT>' if badges else " "
        rows.append(f'<TR><TD PORT="{c}_w" BGCOLOR="{bg}" ALIGN="CENTER">{bd}</TD>'
                    f'<TD BGCOLOR="{bg}" ALIGN="LEFT">{cname}</TD><TD PORT="{c}_e" BGCOLOR="{bg}" ALIGN="LEFT">{tycell}</TD></TR>')
    if only is not None and len(only) < len(t["cols"]):
        rows.append(f'<TR><TD COLSPAN="3" BGCOLOR="white" ALIGN="LEFT"><FONT COLOR="{C["mute"]}" POINT-SIZE="9"><I>bảng ở lược đồ khác</I></FONT></TD></TR>')
    style = ' STYLE="dashed"' if ref else ""
    color = C["mute"] if ref else head
    return f'"{name}" [label=<<TABLE BORDER="1"{style} COLOR="{color}" CELLBORDER="0" CELLSPACING="0" CELLPADDING="4">{"".join(rows)}</TABLE>>];'

def edges_of(t):
    """(bảng cha, cột cha, bảng con, cột con, cột con NOT NULL, cột con duy nhất)"""
    out = []; uq = uniq_cols(t); pk = t["pk"] or [c[0] for c in t["cols"] if "P" in c[2]]
    nn = {c[0] for c in t["cols"] if "N" in c[2] or "P" in c[2]}
    for c, ty, fl, ref in t["cols"]:
        if ref:
            rt, rc = ref.split(".")
            one = c in uq or (pk == [c])
            out.append((rt, rc, t["name"], c, c in nn, one))
    for cols, rt, rcols in t["fks"]:
        one = all(x in pk for x in cols) and len(cols) == len(pk) or cols[0] in uq
        out.append((rt, rcols[0], t["name"], cols[0], all(x in nn for x in cols), one))
    return out

def render(fname, tables, title, rankdir="LR", extra=""):
    names = set(tables); lines = []
    refs = {}
    allE = []
    for n in tables:
        for e in edges_of(BY[n]):
            allE.append(e)
            if e[0] not in names: refs.setdefault(e[0], set()).add(e[1])
    lines.append(f'digraph G {{ graph [rankdir={rankdir}, fontname="{FONT}", fontsize=16, labelloc=t, label=<<B>{html.escape(title)}</B>>, nodesep=0.35, ranksep=0.9, splines=spline, pad=0.3, bgcolor=white];')
    lines.append(f'node [shape=plaintext, fontname="{FONT}", fontsize=10, fontcolor="{C["text"]}"]; edge [color="{C["line"]}", penwidth=1.1, arrowsize=0.9, dir=both];')
    for n in tables: lines.append(node(BY[n]))
    for r, cols in refs.items():
        t = BY[r]; pk = t["pk"] or [c[0] for c in t["cols"] if "P" in c[2]]
        lines.append(node(t, ref=True, only=set(pk) | cols))
    for (pt, pc, ct, cc, nn, one) in allE:
        tail = "teetee" if nn else "teeodot"
        head = "teeodot" if one else "crowodot"
        lines.append(f'"{pt}" -> "{ct}":"{cc}_w" [arrowtail={tail}, arrowhead={head}];')
    lines.append(extra); lines.append("}")
    open(fname + ".dot", "w").write("\n".join(lines))
    subprocess.run(["dot", "-Tpng", "-Gdpi=170", fname + ".dot", "-o", fname + ".png"], check=True)
    subprocess.run(["dot", "-Tsvg", fname + ".dot", "-o", fname + ".svg"], check=True)

render("CSDL02_tai_khoan_danh_muc", ["users", "auth_sessions", "user_preference_aspects", "audit_logs", "brands", "products", "inventory_movements", "aspects", "reviews", "support_tickets"],
       "Lược đồ luận lý - tài khoản, danh mục và đánh giá")
render("CSDL03_mua_ban", ["cart_items", "orders", "order_items", "payments", "order_status_history"],
       "Lược đồ luận lý - giỏ hàng, đơn hàng và thanh toán")
render("CSDL04_phan_tich", ["model_versions", "analysis_runs", "batch_schedule", "aspect_priors", "analysis_results", "aspect_sentiments", "product_aspect_summary", "label_reviews", "review_aspect_feedback", "run_metrics"],
       "Lược đồ luận lý - phân tích và thống kê", rankdir="TB")
print("ok")
