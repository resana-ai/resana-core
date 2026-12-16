from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from resana_core.db import Base, Timestamps, jsonb_dict


class Plan(Timestamps, Base):
    __tablename__ = "plans"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    product: Mapped[str] = mapped_column(String(40), index=True)
    name_fa: Mapped[str] = mapped_column(String(80))
    name_en: Mapped[str] = mapped_column(String(80))
    description_fa: Mapped[str | None] = mapped_column(Text)
    description_en: Mapped[str | None] = mapped_column(Text)
    price_month_irr: Mapped[int] = mapped_column(BigInteger, default=0)
    price_year_irr: Mapped[int] = mapped_column(BigInteger, default=0)
    min_seats: Mapped[int | None] = mapped_column(Integer)
    checkout_item: Mapped[str | None] = mapped_column(String(80))
    price_once_irr: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    limits: Mapped[dict[str, int | None]] = jsonb_dict()
    position: Mapped[int] = mapped_column(Integer, default=0)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    public: Mapped[bool] = mapped_column(Boolean, default=True)


class Subscription(Timestamps, Base):
    __tablename__ = "subscriptions"

    org_id: Mapped[str] = mapped_column(ForeignKey("orgs.id", ondelete="CASCADE"), primary_key=True)
    product: Mapped[str] = mapped_column(String(40), primary_key=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("plans.id"))
    status: Mapped[str] = mapped_column(String(20), default="active")
    seats: Mapped[int | None] = mapped_column(Integer)
    period: Mapped[str] = mapped_column(String(10), default="month")
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    changed_by: Mapped[str | None] = mapped_column(String(40))


class Payment(Timestamps, Base):
    __tablename__ = "payments"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("orgs.id", ondelete="CASCADE"), index=True)
    product: Mapped[str] = mapped_column(String(40))
    plan_id: Mapped[str | None] = mapped_column(String(40))
    seats: Mapped[int | None] = mapped_column(Integer)
    period: Mapped[str] = mapped_column(String(10))
    item: Mapped[str | None] = mapped_column(String(80))
    return_url: Mapped[str | None] = mapped_column(Text)
    amount_irr: Mapped[int] = mapped_column(BigInteger)
    gateway: Mapped[str] = mapped_column(String(20))
    authority: Mapped[str | None] = mapped_column(String(80), unique=True)
    reference_id: Mapped[str | None] = mapped_column(String(80))
    card_mask: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="pending")
    created_by: Mapped[str] = mapped_column(String(40))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure: Mapped[str | None] = mapped_column(Text)


class UsageRecord(Base):
    __tablename__ = "usage_records"

    org_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    product: Mapped[str] = mapped_column(String(40), primary_key=True)
    unit: Mapped[str] = mapped_column(String(60), primary_key=True)
    period: Mapped[str] = mapped_column(String(7), primary_key=True)
    quantity: Mapped[int] = mapped_column(BigInteger, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class UsageReservation(Base):
    """A part of a monthly limit held for work that has started: ``remaining`` counts against the
    limit until the work is reported, given back or the time is over."""

    __tablename__ = "usage_reservations"
    __table_args__ = (
        UniqueConstraint("org_id", "product", "key", name="uq_usage_reservations_key"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("orgs.id", ondelete="CASCADE"))
    product: Mapped[str] = mapped_column(String(40))
    unit: Mapped[str] = mapped_column(String(60))
    key: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[int] = mapped_column(BigInteger)
    remaining: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class UsageKey(Base):
    __tablename__ = "usage_keys"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    request_hash: Mapped[str | None] = mapped_column(String(64))
    org_id: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
