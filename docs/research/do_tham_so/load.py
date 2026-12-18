import pandas as pd, re, sys
import os
D = os.environ.get("VISFD_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"))  # thu muc chua Train/Dev/Test.csv
ASP = ["GENERAL","PERFORMANCE","BATTERY","FEATURES","CAMERA","PRICE","SER&ACC","DESIGN","SCREEN","STORAGE"]
ALL = ASP + ["OTHERS"]
def load(split):
    df = pd.read_csv(f"{D}/{split}.csv")
    df["split"] = split
    return df
def parse(label):
    out = {}
    for m in re.finditer(r"\{([A-Z&]+)(?:#(Positive|Negative|Neutral))?\}", str(label)):
        out[m.group(1)] = m.group(2) or "PRESENT"
    return out
def frame():
    df = pd.concat([load(s) for s in ("Train","Dev","Test")], ignore_index=True)
    lab = df["label"].map(parse)
    for a in ALL:
        df[a] = lab.map(lambda d: d.get(a, "none"))
    return df
