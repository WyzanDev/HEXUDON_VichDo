"""One-off migration (16/11/2026): split the flat hexudon/ package into subpackages.

Moves the modules, moves the solver's C++ sources from experiments/native/ to hexudon/native/src/, moves
compiled helpers to build/native/, and rewrites imports and paths in code and Markdown. Run once from the
project root; it refuses to run again once hexudon/core exists. Kept for the record of what moved where.
"""
from __future__ import annotations

from pathlib import Path
import re
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]

LAYOUT = {
    'core': ['models', 'simulator', 'routing', 'records', 'runtime', 'deadline'],
    'app': ['api', 'cli', 'runner', 'scoreboard'],
    'solvers': ['greedy', 'hybrid', 'coordinated', 'research_v3', 'planning', 'lookahead'],
    'patrol': ['patrol_beam', 'patrol_dp', 'patrol_ils', 'patrol_local', 'patrol_rendezvous', 'patrol_select'],
    'tanker': ['tanker_elastic', 'tanker_timeline', 'joint_tanker'],
    'cover': ['team_cover', 'coverage_repair', 'column_generation', 'exact_routes', 'route_master',
              'short_routes', 'handoff', 'terminal_access', 'terminal_polish'],
    'native': ['native_metric', 'native_search'],
}
WHERE = {module: package for package, modules in LAYOUT.items() for module in modules}
DOCSTRINGS = {
    'core': 'Board model, simulator, routing, run records and time budget.',
    'app': 'Server API client, command line, match runner and scoreboard collector.',
    'solvers': 'Day planners: greedy baseline, hybrid, coordinated, portfolio (research_v3) and dispatch.',
    'patrol': 'Patrol route search and refinement (beam, DP, ILS, local, rendezvous, selection).',
    'tanker': 'Tanker scheduling and refuel timing.',
    'cover': 'Brand coverage: team cover, handoff, column generation, exact routes, route master.',
    'native': 'C++ helpers (sources in src/, binaries built on demand into build/native/).',
}
NAMES = '|'.join(sorted(WHERE, key=len, reverse=True))


def rewrite_python(text: str, inside_package: bool) -> str:
    if inside_package:
        text = re.sub(rf'from \.({NAMES}) import', lambda m: f'from hexudon.{WHERE[m[1]]}.{m[1]} import', text)
    text = re.sub(rf'\bhexudon\.({NAMES})\b', lambda m: f'hexudon.{WHERE[m[1]]}.{m[1]}', text)

    def from_package(match):
        indent, names = match[1], [n.strip() for n in match[2].split(',')]
        if not all(n.split(' as ')[0] in WHERE for n in names):
            return match[0]
        groups = {}
        for n in names:
            groups.setdefault(WHERE[n.split(' as ')[0]], []).append(n)
        return '\n'.join(f'{indent}from hexudon.{g} import {", ".join(v)}' for g, v in groups.items())
    text = re.sub(r'(?m)^([ \t]*)from hexudon import ([A-Za-z_][\w ,]*?)[ \t]*$', from_package, text)
    text = text.replace("'experiments/native/", "'hexudon/native/src/")
    text = text.replace("artifacts/research-next/bin", "build/native").replace("artifacts/research-v3/bin", "build/native")
    return text


def rewrite_markdown(text: str) -> str:
    text = re.sub(rf'hexudon/({NAMES})\.py', lambda m: f'hexudon/{WHERE[m[1]]}/{m[1]}.py', text)
    text = re.sub(rf'\bhexudon\.({NAMES})\b', lambda m: f'hexudon.{WHERE[m[1]]}.{m[1]}', text)
    text = text.replace('experiments/native/', 'hexudon/native/src/')
    return text.replace('artifacts/research-next/bin', 'build/native').replace('artifacts/research-v3/bin', 'build/native')


def loads_snapshot(text: str) -> bool:
    return 'snapshots' in text and 'sys.path' in text


def main():
    package = ROOT / 'hexudon'
    if (package / 'core').exists():
        sys.exit('already migrated')
    for name, modules in LAYOUT.items():
        folder = package / name
        folder.mkdir()
        (folder / '__init__.py').write_text(f'"""{DOCSTRINGS[name]}"""\n')
        for module in modules:
            shutil.move(package / f'{module}.py', folder / f'{module}.py')
    shutil.move(ROOT / 'experiments/native', package / 'native/src')
    build = ROOT / 'build/native'
    build.mkdir(parents=True, exist_ok=True)
    for old in (ROOT / 'artifacts/research-next/bin', ROOT / 'artifacts/research-v3/bin'):
        if old.exists():
            for binary in old.iterdir():
                shutil.move(binary, build / binary.name)
            old.rmdir()

    python_files = [*package.rglob('*.py'), *(ROOT / 'tests').rglob('*.py'), *(ROOT / 'experiments').rglob('*.py'),
                    *(ROOT / 'benchmarks').rglob('*.py'), ROOT / 'online_pvp_client.py',
                    *(ROOT / 'artifacts/goal6-balance').glob('*.py'), *(ROOT / 'artifacts/pvp-research-20261116').glob('*.py'),
                    *(ROOT / 'artifacts/pvp-research-20261116/tests').glob('*.py')]
    skipped = []
    for path in python_files:
        if not path.exists():
            continue
        text = path.read_text()
        if loads_snapshot(text):
            skipped.append(path)
            continue
        new = rewrite_python(text, inside_package=package in path.parents)
        if new != text:
            path.write_text(new)
    # Modules now sit one level deeper: the project root is parents[2].
    for path in package.rglob('*.py'):
        if path.parent != package:
            text = path.read_text()
            new = text.replace('Path(__file__).resolve().parents[1]', 'Path(__file__).resolve().parents[2]')
            if new != text:
                path.write_text(new)
    markdown = [ROOT / 'README.md', ROOT / 'TASK.md', ROOT / 'AGENTS.md', *(ROOT / 'docs').rglob('*.md'),
                *(ROOT / '.agents').rglob('*.md'), *(ROOT / '.claude').rglob('*.md'),
                *(ROOT / 'experiments').rglob('*.md'), *(ROOT / 'benchmarks').rglob('*.md')]
    for path in markdown:
        text = path.read_text()
        new = rewrite_markdown(text)
        if new != text:
            path.write_text(new)
    print('skipped (load a code snapshot):', *[str(p.relative_to(ROOT)) for p in skipped], sep='\n  ')


if __name__ == '__main__':
    main()
