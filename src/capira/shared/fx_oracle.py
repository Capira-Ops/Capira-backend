"""FX Oracle Adapter layer for multi-currency corporate action distributions."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from capira.shared.exceptions import ExternalServiceError


@dataclass(frozen=True)
class FXRateQuote:
    base_currency: str
    quote_currency: str
    rate: Decimal
    source: str
    is_fallback: bool = False


class FXOracleAdapter(Protocol):
    async def get_rate(self, base_currency: str, quote_currency: str) -> FXRateQuote: ...


class ConfigurableFXOracleAdapter:
    """Reference FX oracle with deterministic rates and explicit fallback-cache policy."""

    DEFAULT_USD_RATES: dict[str, Decimal] = {
        "USD": Decimal("1.0000000000"),
        "USDC": Decimal("1.0000000000"),
        "EUR": Decimal("0.9215000000"),
        "GBP": Decimal("0.7890000000"),
        "CHF": Decimal("0.8840000000"),
        "SGD": Decimal("1.3420000000"),
        "NGN": Decimal("1540.0000000000"),
    }

    def __init__(self, source_name: str = "capira_fx_oracle_v1"):
        self.source_name = source_name
        self._rates: dict[str, Decimal] = dict(self.DEFAULT_USD_RATES)
        self._cached_quotes: dict[tuple[str, str], FXRateQuote] = {}
        self.unavailable: bool = False
        self.allow_cached_fallback: bool = True

    def set_rate(self, currency: str, usd_rate: Decimal) -> None:
        self._rates[currency.upper()] = usd_rate

    async def get_rate(self, base_currency: str, quote_currency: str) -> FXRateQuote:
        base = base_currency.upper()
        quote = quote_currency.upper()

        if base == quote:
            return FXRateQuote(
                base_currency=base,
                quote_currency=quote,
                rate=Decimal("1.0000000000"),
                source="identity",
            )

        cache_key = (base, quote)
        if self.unavailable:
            if self.allow_cached_fallback and cache_key in self._cached_quotes:
                cached = self._cached_quotes[cache_key]
                return FXRateQuote(
                    base_currency=base,
                    quote_currency=quote,
                    rate=cached.rate,
                    source=f"{cached.source}:fallback_cache",
                    is_fallback=True,
                )
            raise ExternalServiceError(
                f"FX oracle {self.source_name} is unavailable for {base}/{quote} and no fallback exists"
            )

        if base not in self._rates or quote not in self._rates:
            raise ExternalServiceError(f"Unsupported FX currency pair {base}/{quote}")

        # Cross rate via USD with 10 decimal places precision (NUMERIC(20, 10))
        rate = (self._rates[quote] / self._rates[base]).quantize(Decimal("0.0000000001"))
        result = FXRateQuote(
            base_currency=base,
            quote_currency=quote,
            rate=rate,
            source=self.source_name,
        )
        self._cached_quotes[cache_key] = result
        return result
