"""Tach tu toan bo UIT-ViSFD bang VnCoreNLP (RDRSegmenter) -> vncore_seg.json.
Can: Java 1.8+, pip install JPype1 pandas.
Dat VnCoreNLP-1.2.jar va thu muc models/wordsegmenter/ (vi-vocab, wordsegmenter.rdr)
tu https://github.com/vncorenlp/VnCoreNLP canh tep nay. Du lieu: thu muc data hoac bien VISFD_DIR."""
import os, json
import jpype, jpype.imports
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
D = os.path.abspath(os.environ.get("VISFD_DIR", "data"))
os.chdir(HERE)  # VnCoreNLP tim thu muc models/ theo thu muc hien hanh
jpype.startJVM("-Xmx2g", classpath=[os.path.join(HERE, "VnCoreNLP-1.2.jar")])
from vn.pipeline import VnCoreNLP, Annotation

pipe = VnCoreNLP(jpype.JArray(jpype.JString)(["wseg"]))

def seg(text):
    a = Annotation(text)
    pipe.annotate(a)
    return [str(w.getForm()) for s in a.getSentences() for w in s.getWords()]

res = {}
for s in ["Train", "Dev", "Test"]:
    d = pd.read_csv(os.path.join(D, f"{s}.csv"))
    res[s] = [seg(" ".join(str(c).split())) for c in d["comment"]]
json.dump(res, open("vncore_seg.json", "w"), ensure_ascii=False)
print({k: len(v) for k, v in res.items()})
