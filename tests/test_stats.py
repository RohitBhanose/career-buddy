"""Statistics checked against hand calculations and a published example."""

from __future__ import annotations

import pytest

from career_buddy.radar.stats import benjamini_hochberg, two_proportion_p


def test_two_proportion_hand_calculation():
    # pooled 0.4, standard error sqrt(0.4 * 0.6 * 0.02) = 0.069282, z = 2.88675
    assert two_proportion_p(50, 100, 30, 100) == pytest.approx(0.0038924, abs=1e-7)
    assert two_proportion_p(30, 100, 50, 100) == two_proportion_p(50, 100, 30, 100)


def test_two_proportion_unequal_samples():
    # 0.15 against 0.0875: pooled 0.1, standard error sqrt(0.09 * (1/200 + 1/800)) = 0.023717, z = 2.63523
    assert two_proportion_p(30, 200, 70, 800) == pytest.approx(0.008408, abs=1e-6)


@pytest.mark.parametrize(("x1", "x2"), [(10, 10), (0, 0), (100, 100)])
def test_two_proportion_no_difference(x1, x2):
    assert two_proportion_p(x1, 100, x2, 100) == 1.0


@pytest.mark.parametrize("bad", [(1, 0, 1, 10), (11, 10, 1, 10), (-1, 10, 1, 10)])
def test_two_proportion_rejects_impossible_counts(bad):
    with pytest.raises(ValueError):
        two_proportion_p(*bad)


def test_benjamini_hochberg_published_example():
    # The 15 p-values of Benjamini and Hochberg (1995): four are rejected at 0.05.
    raw = [0.0001, 0.0004, 0.0019, 0.0095, 0.0201, 0.0278, 0.0298, 0.0344, 0.0459, 0.3240,
           0.4262, 0.5719, 0.6528, 0.7590, 1.0000]  # fmt: skip
    expected = [0.0015, 0.0030, 0.0095, 0.035625, 0.0603, 0.0638571, 0.0638571, 0.0645, 0.0765, 0.4860,
                0.5811818, 0.714875, 0.7532308, 0.8132143, 1.0]  # fmt: skip
    adjusted = benjamini_hochberg(raw)
    assert adjusted == pytest.approx(expected, abs=1e-6)
    assert sum(p < 0.05 for p in adjusted) == 4


def test_benjamini_hochberg_keeps_input_order():
    assert benjamini_hochberg([0.04, 0.01, 0.03]) == pytest.approx([0.04, 0.03, 0.04])
    assert benjamini_hochberg([0.6, 0.9]) == pytest.approx([0.9, 0.9])
    assert benjamini_hochberg([]) == []
