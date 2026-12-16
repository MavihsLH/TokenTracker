"""Versioned Decimal pricing catalog, legacy migration rules, overrides, and workload simulator."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

LEGACY_CATALOG_VERSION = "legacy-1.0-migrated"
GEMINI_38_FLASH_EFFECTIVE_UTC = 1798761600  # 2027-01-01T00:00:00Z
GPT_LONG_CONTEXT_PREFIXES = ("gpt-6", "gpt-5.6", "gpt-5.5", "gpt-5.4")
GPT_LONG_CONTEXT_THRESHOLD = 272000  # strictly greater (> 272000)

DEFAULT_EXCLUSIONS = (
    "tool_fees",
    "storage",
    "priority_service",
    "cache_write_premium",
    "regional_pricing",
)

MILLION = Decimal(1_000_000)


def _dec(val: Any) -> Decimal:
    return val if isinstance(val, Decimal) else Decimal(str(val))


@dataclass(frozen=True)
class PriceRecord:
    id: str
    version: str
    provider_family: str
    model_id: str
    currency: str
    input_per_million: Decimal
    cached_per_million: Decimal
    output_per_million: Decimal
    valid_from: int | None = None
    valid_until: int | None = None
    long_context_threshold: int | None = None
    long_context_multipliers: tuple[Decimal, Decimal, Decimal] | None = None
    allow_segment_variant_alias: bool = False
    source_url: str = ""
    checked_at: str | None = None
    verification_status: str = "legacy_snapshot_unverified"
    exclusions: tuple[str, ...] = DEFAULT_EXCLUSIONS

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "version": self.version,
            "provider_family": self.provider_family,
            "model_id": self.model_id,
            "currency": self.currency,
            "rates_per_million": {
                "input": str(self.input_per_million),
                "cached": str(self.cached_per_million),
                "output": str(self.output_per_million),
            },
            "rates_float": [
                float(self.input_per_million),
                float(self.cached_per_million),
                float(self.output_per_million),
            ],
            "valid_from": self.valid_from,
            "valid_until": self.valid_until,
            "long_context_threshold": self.long_context_threshold,
            "long_context_multipliers": (
                [str(m) for m in self.long_context_multipliers]
                if self.long_context_multipliers
                else None
            ),
            "allow_segment_variant_alias": self.allow_segment_variant_alias,
            "source_url": self.source_url,
            "checked_at": self.checked_at,
            "verification_status": self.verification_status,
            "exclusions": list(self.exclusions),
        }


@dataclass
class StepPriceResult:
    status: str  # 'priced' | 'unpriced_unknown_model' | 'unpriced_incomplete_usage'
    amount_usd: Decimal | None
    input_cost_usd: Decimal | None
    cache_cost_usd: Decimal | None
    output_cost_usd: Decimal | None
    saved_usd: Decimal | None
    matched_model: str | None
    trace: dict[str, Any] = field(default_factory=dict)

    @property
    def amount_float(self) -> float | None:
        return float(self.amount_usd) if self.amount_usd is not None else None

    @property
    def input_float(self) -> float | None:
        return float(self.input_cost_usd) if self.input_cost_usd is not None else None

    @property
    def cache_float(self) -> float | None:
        return float(self.cache_cost_usd) if self.cache_cost_usd is not None else None

    @property
    def output_float(self) -> float | None:
        return float(self.output_cost_usd) if self.output_cost_usd is not None else None

    @property
    def saved_float(self) -> float | None:
        return float(self.saved_usd) if self.saved_usd is not None else None


class PriceCatalog:
    """Versioned pricing engine migrating `pricing.json` without changing legacy behavior silently."""

    def __init__(
        self,
        legacy_prices: dict[str, list[float | int]] | None = None,
        *,
        overrides: dict[str, dict[str, Any]] | None = None,
        model_aliases: dict[str, str] | None = None,
        version: str = LEGACY_CATALOG_VERSION,
    ) -> None:
        if legacy_prices is None:
            path = Path(__file__).with_name("pricing.json")
            legacy_prices = json.loads(path.read_text(encoding="utf-8"))
        self.legacy_raw: dict[str, list[float | int]] = dict(legacy_prices)
        self.overrides: dict[str, dict[str, Any]] = dict(overrides or {})
        self.model_aliases: dict[str, str] = {
            k.strip(): v.strip() for k, v in (model_aliases or {}).items() if k and v
        }
        self.version = version if not self.overrides else f"{version}+local-overrides"
        self.records: list[PriceRecord] = []
        self._by_model: dict[str, list[PriceRecord]] = {}
        self._gemini_bases: list[str] = []
        self._build_records()

    def _build_records(self) -> None:
        self.records.clear()
        self._by_model.clear()
        for model_id, rates in self.legacy_raw.items():
            if not isinstance(rates, (list, tuple)) or len(rates) < 3:
                continue
            inp, cached, out = _dec(rates[0]), _dec(rates[1]), _dec(rates[2])
            is_gemini = model_id.startswith("gemini-")
            is_gpt_long = model_id.startswith(GPT_LONG_CONTEXT_PREFIXES)
            provider_family = "google" if is_gemini else ("openai" if model_id.startswith("gpt-") else "custom")
            source_url = (
                "https://aistudio.google.com/docs/pricing"
                if is_gemini
                else ("https://developers.openai.com/api/docs/pricing/" if provider_family == "openai" else "")
            )
            lc_thresh = GPT_LONG_CONTEXT_THRESHOLD if is_gpt_long else None
            lc_mult = (Decimal("2"), Decimal("2"), Decimal("1.5")) if is_gpt_long else None

            if model_id.startswith("gemini-3.8-flash"):
                pre = PriceRecord(
                    id=f"price:{provider_family}:{model_id}:pre-2027",
                    version=self.version,
                    provider_family=provider_family,
                    model_id=model_id,
                    currency="USD",
                    input_per_million=inp,
                    cached_per_million=cached,
                    output_per_million=out,
                    valid_from=None,
                    valid_until=GEMINI_38_FLASH_EFFECTIVE_UTC,
                    allow_segment_variant_alias=True,
                    source_url=source_url,
                )
                post = PriceRecord(
                    id=f"price:{provider_family}:{model_id}:2027-01-01",
                    version=self.version,
                    provider_family=provider_family,
                    model_id=model_id,
                    currency="USD",
                    input_per_million=inp * Decimal("2"),
                    cached_per_million=cached * Decimal("2"),
                    output_per_million=out * Decimal("2"),
                    valid_from=GEMINI_38_FLASH_EFFECTIVE_UTC,
                    valid_until=None,
                    allow_segment_variant_alias=True,
                    source_url=source_url,
                )
                self._add_record(pre)
                self._add_record(post)
            else:
                rec = PriceRecord(
                    id=f"price:{provider_family}:{model_id}:default",
                    version=self.version,
                    provider_family=provider_family,
                    model_id=model_id,
                    currency="USD",
                    input_per_million=inp,
                    cached_per_million=cached,
                    output_per_million=out,
                    long_context_threshold=lc_thresh,
                    long_context_multipliers=lc_mult,
                    allow_segment_variant_alias=is_gemini,
                    source_url=source_url,
                )
                self._add_record(rec)

        for model_id, ov in self.overrides.items():
            if not isinstance(ov, dict):
                continue
            try:
                inp = _dec(ov["input"])
                cached = _dec(ov["cached"])
                out = _dec(ov["output"])
            except (KeyError, ValueError, ArithmeticError):
                continue
            if inp < 0 or cached < 0 or out < 0:
                continue
            is_gemini = model_id.startswith("gemini-")
            has_lc = bool(ov.get("long_context_gt_272k", model_id.startswith(GPT_LONG_CONTEXT_PREFIXES)))
            rec = PriceRecord(
                id=f"price:override:{model_id}",
                version=self.version,
                provider_family=ov.get("provider_family") or ("google" if is_gemini else "custom"),
                model_id=model_id,
                currency="USD",
                input_per_million=inp,
                cached_per_million=cached,
                output_per_million=out,
                valid_from=ov.get("valid_from"),
                valid_until=ov.get("valid_until"),
                long_context_threshold=GPT_LONG_CONTEXT_THRESHOLD if has_lc else None,
                long_context_multipliers=(Decimal("2"), Decimal("2"), Decimal("1.5")) if has_lc else None,
                allow_segment_variant_alias=bool(ov.get("allow_segment_variant_alias", is_gemini)),
                source_url=str(ov.get("source_url") or "local-user-override"),
                checked_at=ov.get("checked_at"),
                verification_status="user_override",
            )
            # Local user override supersedes default records for that exact model_id
            self._by_model[model_id] = [rec]
            self.records = [r for r in self.records if r.model_id != model_id] + [rec]

        # Sort Gemini base slugs longest-first so specific variants match before shorter prefixes
        self._gemini_bases = sorted(
            [m for m, recs in self._by_model.items() if any(r.allow_segment_variant_alias for r in recs)],
            key=len,
            reverse=True,
        )

    def _add_record(self, rec: PriceRecord) -> None:
        self.records.append(rec)
        self._by_model.setdefault(rec.model_id, []).append(rec)

    def legacy_prices_dict(self) -> dict[str, list[float]]:
        """Compatibility `[input, cached, output]` map reflecting base rates and overrides."""
        out: dict[str, list[float]] = {k: list(v) for k, v in self.legacy_raw.items()}
        for model_id, recs in self._by_model.items():
            if recs and recs[0].verification_status == "user_override":
                r = recs[0]
                out[model_id] = [float(r.input_per_million), float(r.cached_per_million), float(r.output_per_million)]
        return out

    def resolve_model(self, raw_model: str | None) -> tuple[str | None, str | None]:
        """Resolve `raw_model` to `(canonical_model_id, alias_reason)`.

        Never prefix-matches arbitrary models; only explicit user aliases or Gemini `-` segment variants.
        """
        if not raw_model:
            return None, None
        cleaned = raw_model.strip()
        if not cleaned:
            return None, None
        if cleaned in self._by_model:
            return cleaned, None
        if cleaned in self.model_aliases:
            target = self.model_aliases[cleaned]
            if target in self._by_model:
                return target, f"explicit_alias:{cleaned}->{target}"
        slug = cleaned.lower().replace(" ", "-")
        if slug in self._by_model:
            return slug, f"normalized_slug:{cleaned}->{slug}"
        if slug in self.model_aliases and self.model_aliases[slug] in self._by_model:
            target = self.model_aliases[slug]
            return target, f"explicit_alias:{slug}->{target}"
        for base in self._gemini_bases:
            if slug.startswith(base + "-"):
                return base, f"gemini_family_variant:{cleaned}->{base}"
        return None, None

    def select_record(self, canonical_model: str, effective_at: float | None) -> PriceRecord | None:
        candidates = self._by_model.get(canonical_model)
        if not candidates:
            return None
        ts = 0.0 if effective_at is None else float(effective_at)
        for rec in candidates:
            if rec.valid_from is not None and ts < rec.valid_from:
                continue
            if rec.valid_until is not None and ts >= rec.valid_until:
                continue
            return rec
        return candidates[-1]

    def price_step(
        self,
        model: str | None,
        uncached_input: int | None,
        cached_input: int | None,
        inclusive_output: int | None,
        *,
        timestamp: float | None = None,
        scenario: str = "historical",
        current_timestamp: float | None = None,
    ) -> StepPriceResult:
        canonical_model, alias_reason = self.resolve_model(model)
        if canonical_model is None:
            return StepPriceResult(
                status="unpriced_unknown_model",
                amount_usd=None,
                input_cost_usd=None,
                cache_cost_usd=None,
                output_cost_usd=None,
                saved_usd=None,
                matched_model=None,
                trace={
                    "catalog_version": self.version,
                    "raw_model": model,
                    "matched_model": None,
                    "status": "unpriced_unknown_model",
                },
            )

        if uncached_input is None or cached_input is None or inclusive_output is None:
            return StepPriceResult(
                status="unpriced_incomplete_usage",
                amount_usd=None,
                input_cost_usd=None,
                cache_cost_usd=None,
                output_cost_usd=None,
                saved_usd=None,
                matched_model=canonical_model,
                trace={
                    "catalog_version": self.version,
                    "raw_model": model,
                    "matched_model": canonical_model,
                    "alias_reason": alias_reason,
                    "status": "unpriced_incomplete_usage",
                },
            )

        effective_ts = current_timestamp if scenario == "current" and current_timestamp is not None else timestamp
        rec = self.select_record(canonical_model, effective_ts)
        if rec is None:
            return StepPriceResult(
                status="unpriced_unknown_model",
                amount_usd=None,
                input_cost_usd=None,
                cache_cost_usd=None,
                output_cost_usd=None,
                saved_usd=None,
                matched_model=None,
                trace={"catalog_version": self.version, "raw_model": model, "status": "unpriced_unknown_model"},
            )

        r_in = rec.input_per_million
        r_cache = rec.cached_per_million
        r_out = rec.output_per_million
        total_input = uncached_input + cached_input
        tier_applied = "standard"
        if (
            rec.long_context_threshold is not None
            and rec.long_context_multipliers is not None
            and total_input > rec.long_context_threshold
        ):
            m_in, m_cache, m_out = rec.long_context_multipliers
            r_in = r_in * m_in
            r_cache = r_cache * m_cache
            r_out = r_out * m_out
            tier_applied = f"long_context_gt_{rec.long_context_threshold}"

        d_uncached = Decimal(uncached_input)
        d_cached = Decimal(cached_input)
        d_output = Decimal(inclusive_output)

        in_cost = (d_uncached * r_in) / MILLION
        cache_cost = (d_cached * r_cache) / MILLION
        out_cost = (d_output * r_out) / MILLION
        total_cost = in_cost + cache_cost + out_cost
        saved = (d_cached * (r_in - r_cache)) / MILLION

        return StepPriceResult(
            status="priced",
            amount_usd=total_cost,
            input_cost_usd=in_cost,
            cache_cost_usd=cache_cost,
            output_cost_usd=out_cost,
            saved_usd=saved,
            matched_model=canonical_model,
            trace={
                "price_record_id": rec.id,
                "catalog_version": self.version,
                "raw_model": model,
                "matched_model": canonical_model,
                "alias_reason": alias_reason,
                "scenario": scenario,
                "effective_at": effective_ts,
                "tier_applied": tier_applied,
                "rates_per_million": {
                    "input": str(r_in),
                    "cached": str(r_cache),
                    "output": str(r_out),
                },
                "verification_status": rec.verification_status,
                "source_url": rec.source_url,
                "exclusions": list(rec.exclusions),
                "formula": "(uncached*r_input + cached*r_cached + inclusive_output*r_output)/1e6",
            },
        )

    def simulate_steps(
        self,
        steps: list[dict[str, Any]],
        target_model: str,
        *,
        cache_mode: str = "recorded",
        custom_cache_ratio: float | None = None,
        scenario: str = "current",
        current_timestamp: float | None = None,
    ) -> dict[str, Any]:
        """Reprice known per-step workloads under `target_model` without altering total input tokens."""
        canonical_target, alias_reason = self.resolve_model(target_model)
        if canonical_target is None:
            return {
                "status": "unknown_target_model",
                "target_model": target_model,
                "matched_model": None,
                "priced_steps": 0,
                "total_steps": len(steps),
                "estimated_cost_usd": None,
                "estimated_saved_usd": None,
                "warnings": [f"Target model '{target_model}' has no configured price record."],
            }

        total_cost = Decimal("0")
        total_saved = Decimal("0")
        priced_count = 0
        skipped_steps = 0
        tier_triggered_steps = 0
        step_results: list[dict[str, Any]] = []
        warnings: list[str] = []

        ratio: Decimal | None = None
        if cache_mode == "no_cache":
            ratio = Decimal("0")
        elif cache_mode == "custom":
            if custom_cache_ratio is None or not (0.0 <= custom_cache_ratio <= 1.0):
                return {
                    "status": "invalid_cache_ratio",
                    "target_model": target_model,
                    "matched_model": canonical_target,
                    "priced_steps": 0,
                    "total_steps": len(steps),
                    "estimated_cost_usd": None,
                    "estimated_saved_usd": None,
                    "warnings": ["Custom cache ratio must be between 0.0 and 1.0."],
                }
            ratio = _dec(custom_cache_ratio)

        for idx, step in enumerate(steps):
            inp = step.get("input_tokens")
            cached = step.get("cached_input_tokens")
            uncached = step.get("uncached_input_tokens")
            out = step.get("output_tokens")
            ts = step.get("timestamp")
            if inp is None and uncached is not None and cached is not None:
                inp = uncached + cached

            if inp is None or out is None:
                skipped_steps += 1
                step_results.append({"step_index": idx, "status": "incomplete_usage", "cost_usd": None})
                continue

            if cache_mode == "recorded":
                if cached is None or uncached is None:
                    skipped_steps += 1
                    step_results.append({"step_index": idx, "status": "missing_recorded_cache_split", "cost_usd": None})
                    continue
                sim_cached, sim_uncached = int(cached), int(uncached)
            else:
                assert ratio is not None
                sim_cached = int((Decimal(inp) * ratio).to_integral_value())
                sim_cached = max(0, min(int(inp), sim_cached))
                sim_uncached = int(inp) - sim_cached

            res = self.price_step(
                canonical_target,
                sim_uncached,
                sim_cached,
                int(out),
                timestamp=ts,
                scenario=scenario,
                current_timestamp=current_timestamp,
            )
            if res.status == "priced" and res.amount_usd is not None and res.saved_usd is not None:
                priced_count += 1
                total_cost += res.amount_usd
                total_saved += res.saved_usd
                if res.trace.get("tier_applied") != "standard":
                    tier_triggered_steps += 1
                step_results.append(
                    {
                        "step_index": idx,
                        "step_id": step.get("id"),
                        "status": "priced",
                        "input_tokens": int(inp),
                        "simulated_cached_tokens": sim_cached,
                        "simulated_uncached_tokens": sim_uncached,
                        "output_tokens": int(out),
                        "cost_usd": float(res.amount_usd),
                        "cost_usd_decimal": str(res.amount_usd),
                        "saved_usd": float(res.saved_usd),
                        "tier_applied": res.trace.get("tier_applied"),
                    }
                )
            else:
                skipped_steps += 1
                step_results.append({"step_index": idx, "status": res.status, "cost_usd": None})

        if skipped_steps:
            warnings.append(f"{skipped_steps} of {len(steps)} steps lacked complete usage counters and were excluded.")
        if tier_triggered_steps:
            warnings.append(f"{tier_triggered_steps} step(s) exceeded the 272K long-context tier threshold.")

        return {
            "status": "ok" if priced_count == len(steps) and priced_count > 0 else ("partial" if priced_count > 0 else "unpriced"),
            "target_model": target_model,
            "matched_model": canonical_target,
            "alias_reason": alias_reason,
            "cache_mode": cache_mode,
            "scenario": scenario,
            "catalog_version": self.version,
            "priced_steps": priced_count,
            "skipped_steps": skipped_steps,
            "total_steps": len(steps),
            "tier_triggered_steps": tier_triggered_steps,
            "estimated_cost_usd": float(total_cost) if priced_count > 0 else None,
            "estimated_cost_decimal": str(total_cost) if priced_count > 0 else None,
            "estimated_saved_usd": float(total_saved) if priced_count > 0 else None,
            "assumptions": [
                "Fixed-workload estimate: assumes identical request sequence, prompt lengths, and output token counts.",
                "Actual model behavior, tool call count, context growth, and reasoning share would differ in real execution.",
            ],
            "warnings": warnings,
            "steps": step_results,
        }


DEFAULT_CATALOG = PriceCatalog()
