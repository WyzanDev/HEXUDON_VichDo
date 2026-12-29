import subprocess

from hexudon.patrol.patrol_ils import ensure_native


def test_ils_accounts_for_time_to_a_required_endpoint():
    rows = [
        '2 4 4 12 4 1 0 3 3 3 42 0',
        '1 2',
        '0 0 1 2 1 3',
        '2 1 3 0 0 2',
        '2 1 1 2 1 2',
        '',
    ]

    def proposals(payload):
        result = subprocess.run([str(ensure_native())], input='\n'.join(payload) + '\n',
                                check=True, capture_output=True, text=True, timeout=5)
        return [tuple(map(int, line.split())) for line in result.stdout.splitlines()]

    assert any(count == 2 for count, *_ in proposals(rows))
    assert proposals([*rows, '2 1 1 6 3 2 2 1 0']) == [(1, 0)]
