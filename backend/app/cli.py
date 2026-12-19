"""Setup and admin commands (run once, in this order, on a fresh database):

    python -m app.cli seed-reference              # aspects, aspect_priors, stub model version
    python -m app.cli load-catalog                # CatalogLoader: brands, products, reviews
    python -m app.cli create-admin --email admin@aspectra.vn --full-name "Quản trị hệ thống"
    python -m app.cli seed-users                  # optional: one sample account per role

A model version delivered by the ML team (a folder in the model volume, ml/MODEL_FORMAT.md):

    python -m app.cli register-model phobert-base-v2-s42   # becomes the candidate (UC22)

Passwords: env ASPECTRA_ADMIN_PASSWORD / ASPECTRA_SEED_PASSWORD, otherwise asked interactively.
Data folders: --catalog-dir / --visfd-dir, or env CATALOG_DIR / VISFD_DIR
(in Docker: /data/catalog and /data/visfd, mounted read-only by infra/docker-compose.yml).
"""

import argparse
import asyncio
import getpass
import json
import os
import sys
from pathlib import Path

from sqlalchemy import select

from app.batch.catalog_loader import CatalogLoader
from app.batch.reference_data import seed_reference
from app.core.db import get_engine, get_sessionmaker
from app.core.security import hash_password
from app.models import User
from app.models.enums import UserRole
from app.repositories.audit import AuditLogRepository


async def create_admin(email: str, full_name: str, password: str) -> int:
    async with get_sessionmaker()() as db:
        if await db.scalar(select(User.id).where(User.role == UserRole.ADMIN).limit(1)):
            raise SystemExit("An admin account already exists; create staff accounts via UC19.")
        if await db.scalar(select(User.id).where(User.email == email)):
            raise SystemExit(f"Email {email} is already used.")
        user = User(
            email=email,
            password_hash=hash_password(password),
            full_name=full_name,
            role=UserRole.ADMIN,
        )
        db.add(user)
        await db.flush()
        await AuditLogRepository(db).add(None, "user.create_initial_admin", "user", user.id)
        await db.commit()
        user_id = user.id
    await get_engine().dispose()
    return user_id


# Sample staff/buyer accounts for development and the demo (UC19 creates real staff).
SAMPLE_USERS: tuple[tuple[UserRole, str, str], ...] = (
    (UserRole.SALES_STAFF, "banhang@aspectra.vn", "Nhân viên bán hàng"),
    (UserRole.CATEGORY_MANAGER, "nganhhang@aspectra.vn", "Quản lý ngành hàng"),
    (UserRole.CS_AGENT, "cskh@aspectra.vn", "Chuyên viên CSKH"),
    (UserRole.BUYER, "nguoimua@aspectra.vn", "Người mua mẫu"),
)


async def seed_users(password: str) -> list[str]:
    created: list[str] = []
    async with get_sessionmaker()() as db:
        audit = AuditLogRepository(db)
        for role, email, full_name in SAMPLE_USERS:
            if await db.scalar(select(User.id).where(User.email == email)):
                continue
            user = User(
                email=email, password_hash=hash_password(password), full_name=full_name, role=role
            )
            db.add(user)
            await db.flush()
            await audit.add(None, "user.seed", "user", user.id, {"role": role.value})
            created.append(email)
        await db.commit()
    await get_engine().dispose()
    return created


async def run_seed_reference(visfd_dir: Path) -> dict[str, object]:
    async with get_sessionmaker()() as db:
        result = await seed_reference(db, visfd_dir)
    await get_engine().dispose()
    return result


async def run_load_catalog(catalog_dir: Path, visfd_dir: Path) -> str:
    async with get_sessionmaker()() as db:
        report = await CatalogLoader(db).run(catalog_dir, visfd_dir)
    await get_engine().dispose()
    return report.summary()


def _password(env: str) -> str:
    password = os.environ.get(env) or getpass.getpass("Password: ")
    if len(password) < 8:
        sys.exit("Password must have at least 8 characters.")
    return password


async def register_model(folder: str) -> tuple[int, dict]:
    """Candidate model version from a model folder; approval goes through UC22 and UC23.
    Values come from params.json (T, tau, OTHERS threshold) and metrics.json (test scores)."""
    from aspectra_ml import ModelParams

    from app.core.config import get_settings
    from app.core.predictor import models_root
    from app.models import ModelVersion
    from app.models.enums import ModelStatus

    path = models_root(get_settings()) / folder
    params = ModelParams.from_folder(path)  # same contract check as serving
    if not (path / "model.safetensors").exists():
        sys.exit(f"{path / 'model.safetensors'} not found")
    metrics_file = path / "metrics.json"
    scores = json.loads(metrics_file.read_text(encoding="utf-8")) if metrics_file.exists() else {}
    async with get_sessionmaker()() as db:
        if await db.scalar(select(ModelVersion.id).where(ModelVersion.name == folder)):
            sys.exit(f"Model version {folder} already exists.")
        if await db.scalar(
            select(ModelVersion.id).where(ModelVersion.status == ModelStatus.CANDIDATE)
        ):
            sys.exit("A candidate already exists; approve or reject it first (UC22).")
        model = ModelVersion(
            name=folder,
            encoder=params.encoder,
            artifact_path=folder,
            temperature=params.temperature,
            tau=params.tau,
            others_threshold=params.others_threshold,
            f1_aspect=scores.get("f1_aspect"),
            f1_sentiment=scores.get("f1_sentiment"),
            metrics=scores.get("metrics", {}),
            status=ModelStatus.CANDIDATE,
        )
        db.add(model)
        await db.flush()
        await AuditLogRepository(db).add(
            None, "model.register", "model_version", model.id, {"artifact_path": folder}
        )
        await db.commit()
        model_id = model.id
    await get_engine().dispose()
    return model_id, {
        "temperature": params.temperature,
        "tau": params.tau,
        "others_threshold": params.others_threshold,
        **{k: scores.get(k) for k in ("f1_aspect", "f1_sentiment")},
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("create-admin", help="create the first system admin account")
    p.add_argument("--email", required=True)
    p.add_argument("--full-name", required=True)
    visfd_default = Path(os.environ.get("VISFD_DIR", "data/raw/visfd"))
    catalog_default = Path(os.environ.get("CATALOG_DIR", "docs/research/nhom_b"))
    p = sub.add_parser("seed-reference", help="aspects, aspect_priors, stub model version")
    p.add_argument("--visfd-dir", type=Path, default=visfd_default)
    p = sub.add_parser("load-catalog", help="CatalogLoader: brands, products, reviews")
    p.add_argument("--catalog-dir", type=Path, default=catalog_default)
    p.add_argument("--visfd-dir", type=Path, default=visfd_default)
    sub.add_parser("seed-users", help="one sample account per staff role and a buyer")
    p = sub.add_parser("build-monitor-baseline", help="Train vocabulary, OOV and length baselines")
    p.add_argument("--visfd-dir", type=Path, default=visfd_default)
    p = sub.add_parser("register-model", help="a model folder becomes the candidate version")
    p.add_argument("folder", help="folder name in the model volume, e.g. phobert-base-v2-s42")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    if args.command == "create-admin":
        password = _password("ASPECTRA_ADMIN_PASSWORD")
        email, name = args.email.strip().lower(), args.full_name.strip()
        user_id = asyncio.run(create_admin(email, name, password))
        print(f"Admin account created (id={user_id}).")
    elif args.command == "seed-reference":
        result = asyncio.run(run_seed_reference(args.visfd_dir))
        print(f"aspects: {result['aspects']}; stub model created: {result['stub_model_created']}")
        for code, (p_pos, p_neg) in sorted(result["rates"].items()):
            print(f"  {code:12} P_global {p_pos:.4f}  P_global_neg {p_neg:.4f}")
    elif args.command == "load-catalog":
        print(asyncio.run(run_load_catalog(args.catalog_dir, args.visfd_dir)))
    elif args.command == "build-monitor-baseline":
        from app.batch.baseline_builder import build
        from app.core.predictor import get_predictor

        print(build(get_predictor().preprocessor, args.visfd_dir))
    elif args.command == "register-model":
        model_id, summary = asyncio.run(register_model(args.folder))
        print(f"Candidate model version {args.folder} registered (id={model_id}): {summary}")
    elif args.command == "seed-users":
        created = asyncio.run(seed_users(_password("ASPECTRA_SEED_PASSWORD")))
        print(f"created: {', '.join(created) or 'none (all exist)'}")


if __name__ == "__main__":
    main()
