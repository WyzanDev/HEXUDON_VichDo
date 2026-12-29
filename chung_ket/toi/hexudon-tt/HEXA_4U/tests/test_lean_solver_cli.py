from __future__ import annotations

import io
import json
from unittest.mock import patch

from hexudon_solver import __main__ as solver_main


def test_lean_solver_cli_emits_only_raw_plan_json():
    envelope = {"schema_version": "hexudon.solver.input/v1", "snapshot": {}}
    expected = {"game_id": "game-1", "day": 0, "actions": [[-4], [-4], [-4]]}
    output = io.StringIO()
    stdin = io.TextIOWrapper(io.BytesIO(json.dumps(envelope).encode("utf-8")))
    with patch.object(solver_main.sys, "stdin", stdin), \
         patch.object(solver_main.sys, "stdout", output), \
         patch.object(solver_main, "solve", return_value=expected):
        code = solver_main.main()

    assert code == 0
    assert json.loads(output.getvalue()) == expected
