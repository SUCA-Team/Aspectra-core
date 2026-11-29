"""Preprocessor, report 5.2.6 steps 2-4 and class diagram (DACN_05: Preprocessor owns
WordSegmenter and TeencodeDictionary).

Training and serving MUST use this exact chain, so text reaches the model as it did in training.
"""

from aspectra_ml.preprocess.normalize import normalize
from aspectra_ml.preprocess.segmenter import WordSegmenter
from aspectra_ml.preprocess.teencode import TeencodeDictionary


class Preprocessor:
    def __init__(self, segmenter: WordSegmenter, teencode: TeencodeDictionary) -> None:
        self.segmenter = segmenter
        self.teencode = teencode

    def normalize(self, text: str) -> str:
        return normalize(text)

    def expand_teencode(self, text: str) -> str:
        return self.teencode.expand(text)

    def segment(self, text: str) -> str:
        return " ".join(self.segmenter.segment(text))

    def process(self, text: str) -> str:
        """normalize -> expand_teencode -> segment; output is the model input string."""
        return self.segment(self.expand_teencode(self.normalize(text)))
