import pytest

from experiments.legacy.compare_current_best import choose_best, reference_best_by_id, score_key


def candidate(score, solver='hybrid-v1', scope='frozen'):
    return {'score': score, 'solver': solver, 'scope': scope}


def test_best_score_prioritizes_variety_before_servings():
    many_parts = candidate([20, 199, 1000])
    full_coverage = candidate([20, 200, 1])
    assert choose_best([many_parts, full_coverage]) is full_coverage


def test_best_is_one_real_match_not_componentwise_maximum():
    first = candidate([20, 190, 10])
    second = candidate([19, 200, 1000])
    assert choose_best([first, second])['score'] == [20, 190, 10]


def test_frozen_variant_is_preferred_when_scores_tie():
    experimental = candidate([15, 150, 700], solver='attempt', scope='experimental')
    frozen = candidate([15, 150, 700], solver='coordinated-v2')
    assert choose_best([experimental, frozen]) is frozen


def test_reference_uses_game_id_and_excludes_prefixes():
    rows = [
        {'game': 'practice-id', 'question': 'Q01', 'score': [20, 200, 600], 'complete_match': True},
        {'game': 'mock-id', 'question': 'Q01', 'score': [20, 200, 700], 'complete_match': True},
        {'game': 'practice-id', 'question': 'Q01', 'score': [99, 999, 9999], 'complete_match': False},
    ]
    result = reference_best_by_id(rows)
    assert result['practice-id']['score'] == [20, 200, 600]
    assert result['mock-id']['score'] == [20, 200, 700]
    assert result.get('another-mock-id') is None


@pytest.mark.parametrize('score', [[1, 2], [1, 2, -1], [1, True, 3], [1, 2, None]])
def test_malformed_score_is_rejected(score):
    with pytest.raises(ValueError):
        score_key(score)
