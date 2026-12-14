"""Fail-closed spend and capacity guards, checked before every provider call (ADR-0004, ADR-0006).

- Monthly USD budget (`LLM_MONTHLY_BUDGET_USD`). A model that can't be priced is refused. A billed
  model is refused when the budget is 0, or when month-to-date spend plus the call's worst case
  (estimated prompt + `max_completion_tokens`) would exceed it. Free-tier and local models cost 0
  and pass.
- Daily token budget (`LLM_DAILY_TOKEN_BUDGET`, 0 = off). Keeps this process under the Groq free
  tier's tokens-per-day cap, so members get "coach is busy, try again tomorrow" from us instead of
  a run of daily-cap 429s.
- Per-member daily share (`LLM_MEMBER_DAILY_TOKEN_SHARE`, 0 = off). The daily budget is shared by
  plans, nutrition and the coach, so one member could use all of it. A call is refused (`LLMBusy`,
  reason `member_daily_token_budget`) when the member's tokens today, plus what their calls in
  flight reserved, plus this call's worst case (estimated prompt + completion cap) would exceed
  the share. A call with no member (evals, scripts) only meets the global cap.

All ledgers are in-process: they reset on restart and aren't shared between workers. That is
enough while every configured model is free (the monthly guard then never has anything to add up).
A durable ledger is a prerequisite for ever setting `billed=True` in pricing.py.
"""

import math
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol

from app.services.llm.pricing import ModelPrice
from app.services.llm.types import LLMBusy, LLMUnavailable

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


class SpendLedger(Protocol):
    def month_to_date_usd(self, now: datetime) -> float: ...
    def add_usd(self, amount: float, now: datetime) -> None: ...


@dataclass
class InMemoryLedger:
    """Spend per calendar month and tokens per UTC day, for one process."""

    _usd: dict[tuple[int, int], float] = field(default_factory=dict)
    _tokens: dict[str, int] = field(default_factory=dict)
    _member_tokens: dict[tuple[str, str], int] = field(default_factory=dict)
    _member_reserved: dict[str, int] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def month_to_date_usd(self, now: datetime) -> float:
        with self._lock:
            return self._usd.get((now.year, now.month), 0.0)

    def add_usd(self, amount: float, now: datetime) -> None:
        with self._lock:
            key = (now.year, now.month)
            self._usd[key] = self._usd.get(key, 0.0) + amount

    def tokens_today(self, now: datetime) -> int:
        with self._lock:
            return self._tokens.get(now.date().isoformat(), 0)

    def add_tokens(self, tokens: int, now: datetime) -> None:
        with self._lock:
            key = now.date().isoformat()
            self._tokens[key] = self._tokens.get(key, 0) + tokens

    def member_tokens_today(self, now: datetime, member: str) -> int:
        with self._lock:
            return self._member_tokens.get((now.date().isoformat(), member), 0)

    def member_reserved(self, member: str) -> int:
        with self._lock:
            return self._member_reserved.get(member, 0)

    def try_reserve(self, member: str, tokens: int, now: datetime, share: int) -> bool:
        """Atomically: reserve `tokens` for `member` if today's use + reservations + `tokens`
        fits in `share`. Two calls of one member at once can't both pass the last of it."""
        with self._lock:
            used = self._member_tokens.get((now.date().isoformat(), member), 0)
            held = self._member_reserved.get(member, 0)
            if used + held + tokens > share:
                return False
            self._member_reserved[member] = held + tokens
            return True

    def settle(self, member: str, reserved: int, tokens: int, now: datetime) -> None:
        """Replace a reservation by what the call really used (0 when it failed)."""
        with self._lock:
            left = self._member_reserved.get(member, 0) - reserved
            if left > 0:
                self._member_reserved[member] = left
            else:
                self._member_reserved.pop(member, None)
            if tokens:
                today = now.date().isoformat()
                key = (today, member)
                self._member_tokens[key] = self._member_tokens.get(key, 0) + tokens
                # keep only today's counts: the dict can't grow with the days
                for old in [k for k in self._member_tokens if k[0] != today]:
                    del self._member_tokens[old]


def seconds_until_utc_midnight(now: datetime) -> float:
    tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return math.ceil((tomorrow - now).total_seconds())


@dataclass(frozen=True)
class Reservation:
    """Tokens held for one call of one member until it is recorded or released."""

    member: str | None = None
    tokens: int = 0


class BudgetGuard:
    def __init__(
        self,
        *,
        monthly_budget_usd: float,
        daily_token_budget: int,
        member_daily_token_share: int = 0,
        ledger: InMemoryLedger | None = None,
        clock: Clock = utc_now,
    ) -> None:
        self.monthly_budget_usd = monthly_budget_usd
        self.daily_token_budget = daily_token_budget
        self.member_daily_token_share = member_daily_token_share
        self.ledger = ledger or InMemoryLedger()
        self._clock = clock

    def check(
        self,
        price: ModelPrice | None,
        est_tokens_in: int,
        max_tokens_out: int,
        member: str | None = None,
    ) -> Reservation:
        """Raise before the call if it must not happen. Otherwise return the reservation to pass
        to `record` (the call happened) or `release` (it didn't)."""
        if price is None:
            raise LLMUnavailable("unpriced_model")
        now = self._clock()
        if price.billed:
            if self.monthly_budget_usd <= 0:
                raise LLMUnavailable("budget_refused")
            worst = price.billed_cost(est_tokens_in, max_tokens_out)
            if self.ledger.month_to_date_usd(now) + worst > self.monthly_budget_usd:
                raise LLMUnavailable("budget_refused")
        if self.daily_token_budget > 0 and self.ledger.tokens_today(now) >= self.daily_token_budget:
            raise LLMBusy("daily_token_budget", seconds_until_utc_midnight(now))
        share = self.member_daily_token_share
        if share > 0 and member is not None:
            worst_tokens = est_tokens_in + max_tokens_out
            if not self.ledger.try_reserve(member, worst_tokens, now, share):
                raise LLMBusy("member_daily_token_budget", seconds_until_utc_midnight(now))
            return Reservation(member, worst_tokens)
        return Reservation()

    def record(
        self,
        price: ModelPrice,
        tokens_in: int,
        tokens_out: int,
        reservation: Reservation | None = None,
    ) -> None:
        now = self._clock()
        total = tokens_in + tokens_out
        self.ledger.add_tokens(total, now)
        if reservation is not None and reservation.member is not None:
            self.ledger.settle(reservation.member, reservation.tokens, total, now)
        cost = price.billed_cost(tokens_in, tokens_out)
        if cost:
            self.ledger.add_usd(cost, now)

    def release(self, reservation: Reservation) -> None:
        """The call produced no usage (refused, failed): give the reservation back."""
        if reservation.member is not None:
            self.ledger.settle(reservation.member, reservation.tokens, 0, self._clock())
