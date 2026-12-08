from dataclasses import dataclass
from itertools import combinations

import numpy as np

CRITERIA = ("Pokrycie", "Czas dojścia", "Koszt 10-letni", "Pojemność", "Ochrona")
PAIRS = tuple(combinations(range(len(CRITERIA)), 2))
PROFILE_COVERAGE = "Pokrycie przede wszystkim"
PROFILE_COST = "Koszt przede wszystkim"
PROFILE_COMPARISONS = {
    PROFILE_COVERAGE: (5, 3, 4, 4, -3, -2, -2, 2, 2, 1),
    PROFILE_COST: (3, -5, 2, 2, -8, -2, -2, 6, 6, 1),
}
CONSISTENCY_LIMIT = 0.10
SAATY_SCALE = (*range(-9, -1), *range(1, 10))


@dataclass(frozen=True)
class Preferences:
    matrix: tuple[tuple[float, ...], ...]
    weights: tuple[float, ...]
    consistency_ratio: float

    @property
    def consistent(self) -> bool:
        return self.consistency_ratio <= CONSISTENCY_LIMIT


def ahp_preferences(comparisons: tuple[int, ...]) -> Preferences:
    if len(comparisons) != len(PAIRS) or any(value not in SAATY_SCALE for value in comparisons):
        raise ValueError("AHP wymaga dziesięciu porównań z odwrotnej skali Saaty'ego.")

    size = len(CRITERIA)
    matrix = np.ones((size, size))
    for (row, column), comparison in zip(PAIRS, comparisons):
        ratio = comparison if comparison > 0 else -1 / comparison
        matrix[row, column] = ratio
        matrix[column, row] = 1 / ratio

    eigenvalues, eigenvectors = np.linalg.eig(matrix)
    principal = eigenvalues.real.argmax()
    weights = np.abs(eigenvectors[:, principal].real)
    weights /= weights.sum()
    consistency_index = (float(eigenvalues[principal].real) - size) / (size - 1)
    return Preferences(
        tuple(map(tuple, matrix.tolist())),
        tuple(weights.tolist()),
        max(0.0, consistency_index / 1.12),
    )
