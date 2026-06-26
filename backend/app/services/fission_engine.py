from __future__ import annotations

import itertools
import math
import random
from collections.abc import Iterable, Mapping, Sequence


class FissionEngine:
    """Generate low-duplication copy variants from a five-dimension matrix."""

    REQUIRED_KEYS = ("scene", "subject", "suffix", "advantage", "call_to_action")

    def __init__(self, *, rng: random.Random | None = None, sample_multiplier: int = 4) -> None:
        self._rng = rng or random.Random()
        self._sample_multiplier = max(1, sample_multiplier)

    def generate_combinations(
        self,
        matrix_data: Mapping[str, Sequence[str] | None],
        max_limit: int = 500,
    ) -> list[str]:
        """Return unique sentence combinations from the five-dimension matrix.

        The method keeps empty dimension items valid, de-duplicates repeated
        entries, and uses random sampling when the Cartesian product would
        exceed ``max_limit``.
        """

        if max_limit <= 0:
            raise ValueError("max_limit must be greater than zero")

        normalized_matrix = self._normalize_matrix(matrix_data)
        dimension_values = [normalized_matrix[key] for key in self.REQUIRED_KEYS]
        total_combinations = math.prod(len(values) for values in dimension_values)

        if total_combinations == 0:
            return []

        if total_combinations <= max_limit:
            return self._collect_unique_sentences(itertools.product(*dimension_values), max_limit=max_limit)

        sampled_indices = self._rng.sample(
            range(total_combinations),
            k=min(total_combinations, max_limit * self._sample_multiplier),
        )
        sampled_combinations = (
            self._decode_index(index=index, dimension_values=dimension_values) for index in sampled_indices
        )
        sampled_results = self._collect_unique_sentences(sampled_combinations, max_limit=max_limit)
        if len(sampled_results) >= max_limit:
            return sampled_results

        fallback_results = self._collect_unique_sentences(
            itertools.product(*dimension_values),
            max_limit=max_limit,
            existing=sampled_results,
        )
        return fallback_results

    def _normalize_matrix(self, matrix_data: Mapping[str, Sequence[str] | None]) -> dict[str, list[str]]:
        return {
            key: self._normalize_dimension(matrix_data.get(key))
            for key in self.REQUIRED_KEYS
        }

    def _normalize_dimension(self, values: Sequence[str] | None) -> list[str]:
        if not values:
            return [""]

        normalized: list[str] = []
        seen: set[str] = set()
        for raw_value in values:
            value = str(raw_value or "").strip()
            if value not in seen:
                seen.add(value)
                normalized.append(value)

        return normalized or [""]

    def _collect_unique_sentences(
        self,
        combinations: Iterable[Sequence[str]],
        *,
        max_limit: int,
        existing: Sequence[str] | None = None,
    ) -> list[str]:
        results = list(existing or [])
        seen = set(results)

        for combination in combinations:
            sentence = self._render_sentence(combination)
            if not sentence or sentence in seen:
                continue

            seen.add(sentence)
            results.append(sentence)
            if len(results) >= max_limit:
                break

        return results

    def _decode_index(self, *, index: int, dimension_values: Sequence[Sequence[str]]) -> tuple[str, ...]:
        remainder = index
        decoded: list[str] = []

        for values in reversed(dimension_values):
            base = len(values)
            remainder, current_index = divmod(remainder, base)
            decoded.append(values[current_index])

        decoded.reverse()
        return tuple(decoded)

    def _render_sentence(self, parts: Sequence[str]) -> str:
        return " ".join(part for part in parts if part).strip()
