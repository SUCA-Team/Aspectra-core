from datetime import date

from pydantic import BaseModel

from app.models.enums import AnomalyFlag, Polarity, ReviewSource


class BrandOut(BaseModel):
    id: int
    name: str


class AspectOut(BaseModel):
    code: str
    name_vi: str
    sort_order: int


class AspectHighlight(BaseModel):
    aspect_code: str
    ratio: float  # raw share of positive (or negative) mentions
    n_total: int


class ProductCard(BaseModel):
    id: int
    name: str
    brand: str
    brand_id: int
    price: int
    image_url: str | None
    avg_star: float | None  # None: no review yet
    review_count: int
    stock: int
    is_new: bool  # no aspect has enough data (>= C = 8 mentions) yet
    # Highest praise / complaint share among aspects with enough data, GENERAL excluded (MH-01).
    top_praise: AspectHighlight | None
    top_complaint: AspectHighlight | None


class ProductDetail(ProductCard):
    sku: str
    description: str | None
    images: list[str]  # gallery; image_url stays the cover image
    specs: dict
    data_group: str
    status: str


class AspectStat(BaseModel):
    code: str
    name_vi: str
    n_pos: int
    n_neg: int
    n_neu: int
    n_total: int
    smoothed_score: float  # smoothed positive score (công thức 5.2)
    enough_data: bool  # n_total >= C (= 8); otherwise show "chưa đủ dữ liệu thống kê" + n_total
    anomaly: AnomalyFlag


class ProductAspects(BaseModel):
    product_id: int
    run_id: int | None  # published run the statistics come from; None before the first run
    aspects: list[AspectStat]


class ReviewLabel(BaseModel):
    aspect_code: str
    polarity: Polarity


class ReviewOut(BaseModel):
    id: int
    content: str
    star: int
    posted_at: date | None
    source: ReviewSource  # user: written after a delivered order ("Đã mua hàng")
    labels: list[ReviewLabel]  # every aspect label of the review (confidence >= tau)


class RecommendedAspect(BaseModel):
    code: str
    smoothed_score: float
    positive_rate: float | None  # raw n_pos / n_total, None when n_total = 0
    n_total: int
    enough_data: bool


class Recommendation(BaseModel):
    product: ProductCard
    score: float  # mean smoothed score over the chosen aspects
    enough_data: bool  # False if any chosen aspect has fewer than C mentions
    explanation: str
    aspects: list[RecommendedAspect]
