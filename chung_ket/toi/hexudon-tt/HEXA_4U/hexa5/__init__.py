"""HEXA5: HEXA4U with the FLEET3 h3 type choice and FIBO3's FBUD by default.

The C++ core is hexa5/core/hexa5.cpp: HEXA4U's core under HEXA5_* names plus FBUD (HEXA5_FBUD = 1: with no refueler
in the team, patrols make their fuel last the match). With a refueler, or HEXA5_FBUD=0, days are played as by HEXA4U.
The type choice is hexa/fleet.py: engine hexa5 uses FLEET3 arm h3 unless `HEXA4_FLEET` says otherwise
(2026-12-01, hexa5/README.md). The Python drivers are shared with hexa/.
"""
