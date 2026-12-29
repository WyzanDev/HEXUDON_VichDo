"""Stage 3 (p3hd): native build profile switch.

HEXUDON_BUILD=fast (default): sources in experiments/native (fast integer input parser), flags -march=x86-64-v3
-ffp-contract=off (no fast-math), libraries in artifacts/<name>-fast/bin.
HEXUDON_BUILD=base: the original sources (experiments/native_base), original flags and the original prebuilt files in
artifacts/<name>/bin (the .so / helper binaries of pkg-p3hc).
Both profiles keep the search order; the library / binary file names are the source digests as before."""
import os

PROFILE = os.environ.get('HEXUDON_BUILD', 'fast')
FAST = PROFILE != 'base'
# x86-64-v3 = AVX2/BMI2/FMA (Tiger Lake laptop, Ryzen remotes). -ffp-contract=off keeps the float results of the base build.
EXTRA = ['-march=x86-64-v3', '-ffp-contract=off'] if FAST else []


def src(root, name):
    return root / ('experiments/native' if FAST else 'experiments/native_base') / name


def bindir(root, which='research-next'):
    return root / 'artifacts' / ('research-' + which + ('-fast' if FAST else '')) / 'bin'
