from datetime import date

from pydantic import BaseModel

from app.models.enums import AnomalyFlag, Polarity


class BrandOut(BaseModel):
    id: int
    name: str


class AspectOut(BaseModel):
    code: str
    name_vi: str
    sort_order: int


class ProductCard(BaseModel):
    id: int
    name: str
    brand: str
    price: int
    image_url: str | None
    avg_star: float | None  # None: no review yet
    review_count: int


class ProductDetail(ProductCard):
    brand_id: int
    specs: dict
    data_group: str
    stock: int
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
