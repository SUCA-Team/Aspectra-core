"""The 10 UIT-ViSFD aspects in the fixed order of the model's label vector (report 5.2.6, step 5).

PROVISIONAL ORDER (alphabetical): the ML team must confirm the order used in training.
A model folder declares its own `aspect_order` in params.json; loading fails if it differs from
ASPECT_ORDER, so a wrong order can never silently swap aspects (e.g. BATTERY read as CAMERA).
"""

ASPECT_ORDER: tuple[str, ...] = (
    "BATTERY",
    "CAMERA",
    "DESIGN",
    "FEATURES",
    "GENERAL",
    "PERFORMANCE",
    "PRICE",
    "SCREEN",
    "SER&ACC",
    "STORAGE",
)

# Softmax class index per aspect (report 5.2.6 step 5): 0 = not mentioned.
NOT_MENTIONED = 0
POLARITY_BY_CLASS: dict[int, str] = {1: "positive", 2: "negative", 3: "neutral"}
