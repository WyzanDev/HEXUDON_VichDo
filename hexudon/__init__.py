"""HEXUDON solver. Days and agent indices are zero-based.

Layout (since 16/11/2026): core/ (model, simulator, routing, records), app/ (API, CLI, runner, scoreboard),
solvers/ (day planners), patrol/, tanker/, cover/ (brand coverage) and native/ (C++ helpers in native/src).

Old flat module names such as ``hexudon.team_cover`` still import, as aliases of the new modules, so scripts
written before the move keep working. New code should import the new paths.
"""
from __future__ import annotations

import importlib
import importlib.abc
import importlib.util
import sys

_LEGACY = {
    **dict.fromkeys(['models', 'simulator', 'routing', 'records', 'runtime', 'deadline'], 'core'),
    **dict.fromkeys(['api', 'cli', 'runner', 'scoreboard'], 'app'),
    **dict.fromkeys(['greedy', 'hybrid', 'coordinated', 'research_v3', 'planning', 'lookahead'], 'solvers'),
    **dict.fromkeys(['patrol_beam', 'patrol_dp', 'patrol_ils', 'patrol_local', 'patrol_rendezvous',
                     'patrol_select'], 'patrol'),
    **dict.fromkeys(['tanker_elastic', 'tanker_timeline', 'joint_tanker'], 'tanker'),
    **dict.fromkeys(['team_cover', 'coverage_repair', 'column_generation', 'exact_routes', 'route_master',
                     'short_routes', 'handoff', 'terminal_access', 'terminal_polish', 'independent_columns'], 'cover'),
    **dict.fromkeys(['native_metric', 'native_search'], 'native'),
}


class _Alias(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, fullname, path=None, target=None):
        head, _, name = fullname.partition('.')
        if head == __name__ and name in _LEGACY:
            return importlib.util.spec_from_loader(fullname, self)
        return None

    def create_module(self, spec):
        _, _, name = spec.name.partition('.')
        return importlib.import_module(f'{__name__}.{_LEGACY[name]}.{name}')

    def exec_module(self, module):
        sys.modules[f'{__name__}.{module.__name__.rpartition(".")[2]}'] = module


sys.meta_path.insert(0, _Alias())
