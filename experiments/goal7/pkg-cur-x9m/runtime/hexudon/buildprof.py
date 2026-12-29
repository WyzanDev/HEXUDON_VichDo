"""x5 (CUR + p3hd memo): native build profile switch, adapted to the CUR package.
HEXUDON_BUILD=base (default): sources in experiments/native (CUR's, incl. R1 decode.cpp), original flags and the
prebuilt files in artifacts/research-<name>/bin. This is byte-for-byte the CUR build.
HEXUDON_BUILD=fast: same sources, extra flags -march=x86-64-v3 -ffp-contract=off, libraries in artifacts/research-<name>-fast/bin
(compiled on demand; not shipped; research only). File names stay the source digests."""
import os

PROFILE = os.environ.get('HEXUDON_BUILD', 'base')
FAST = PROFILE != 'base'
EXTRA = ['-march=x86-64-v3', '-ffp-contract=off'] if FAST else []


def src(root, name):
    return root / 'experiments/native' / name


def bindir(root, which='research-next'):
    return root / 'artifacts' / ('research-' + which + ('-fast' if FAST else '')) / 'bin'
