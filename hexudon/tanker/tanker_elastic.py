"""Try tanker contacts that spend idle patrol time on a wait at the meeting."""
from __future__ import annotations

from dataclasses import dataclass
import subprocess

from hexudon.core.models import Kind
from hexudon.patrol.patrol_dp import command_boundaries
from hexudon.core.simulator import InvalidPlan, simulate_day
from hexudon.tanker.tanker_timeline import TankerScheduler, ensure_native, movement_timeline


@dataclass(frozen=True)
class Contact:
    cut: int
    wait: int
    reward: int


def patrol_contacts(board, roads, agent, commands, steps, target_fuel, max_wait):
    cells, spent, needed = movement_timeline(board, roads, agent, commands, steps)
    total = spent[-1]
    mandatory = total > agent.fuel
    baseline = max(0, min(target_fuel, agent.fuel - total))
    contacts = {}

    def add(t, cell, used, cut, wait):
        remaining = total - used
        if remaining > board.fuel_limit:
            return
        gain = min(target_fuel, board.fuel_limit - remaining) - baseline
        reward = max(0, 2 * gain - wait)
        if not (mandatory or reward):
            return
        old = contacts.get((t, cell))
        if old is None or (reward, -wait) > (old.reward, -old.wait):
            contacts[t, cell] = Contact(cut, wait, reward)

    for t, (cell, used, need) in enumerate(zip(cells, spent, needed, strict=True)):
        if need <= agent.fuel:
            add(t, cell, used, 0, 0)

    boundaries = command_boundaries(board, agent, roads, commands, steps)
    if len(boundaries) > 1 and boundaries[-1][0] == boundaries[-2][0]:
        boundaries.pop()  # The synthetic end frame is already in the contact table.
    slack = min(max_wait, steps - boundaries[-1][1])
    for cut, elapsed, cell in boundaries[:-1]:
        used = spent[elapsed]
        if used > agent.fuel:
            break
        for wait in range(1, slack + 1):
            add(elapsed + wait, cell, used, cut, wait)
    return mandatory, contacts


def plan(board, roads, agents, actions, steps, *, target_fuel, max_wait=8,
         penalties=None, end_pos=None, scheduler=None):
    """Schedule at most one required fill per patrol and replay the resulting day."""
    tankers = [i for i, agent in enumerate(agents) if agent.kind == Kind.REFUEL]
    patrols = [i for i, agent in enumerate(agents) if agent.kind == Kind.PATROL]
    if len(tankers) != 1 or not 1 <= len(patrols) <= 6:
        return None
    tanker, = tankers
    if scheduler is None:
        scheduler = TankerScheduler(board, roads, steps, penalties or {})
    mandatory, contacts, contact_rows = 0, [], []
    for k, i in enumerate(patrols):
        needed, events = patrol_contacts(board, roads, agents[i], actions[i], steps, target_fuel, max_wait)
        if needed:
            if not events:
                return None
            mandatory |= 1 << k
        contacts.append(events)
        contact_rows.extend(f'{t} {p} {k} {event.reward}' for (t, p), event in events.items())
    header = f'{len(scheduler.grid)} {steps} {agents[tanker].pos} {len(patrols)} {mandatory} {len(contact_rows)}'
    rows = [header, *scheduler.grid, *contact_rows]
    if end_pos is not None:
        rows.append(str(end_pos))
    output = subprocess.run([str(ensure_native())], input='\n'.join(rows) + '\n', text=True,
                            capture_output=True, check=True, timeout=5).stdout.strip()
    if output == 'none':
        return None
    tanker_moves = []
    for cmd in map(int, output.split()):
        if cmd == -1 and tanker_moves and tanker_moves[-1] < 0:
            tanker_moves[-1] -= 1
        else:
            tanker_moves.append(cmd)
    cells = movement_timeline(board, roads, agents[tanker], tanker_moves, steps)[0]
    planned = list(actions)
    planned[tanker] = tanker_moves
    for k, i in enumerate(patrols):
        hits = (event for t, p in enumerate(cells) if (event := contacts[k].get((t, p))) is not None)
        meeting = max(hits, key=lambda event: (event.reward, -event.wait), default=None)
        if meeting is None:
            if mandatory & (1 << k):
                raise RuntimeError('Native tanker missed a required contact')
        elif meeting.wait:
            route = actions[i]
            planned[i] = [*route[:meeting.cut], -meeting.wait, *route[meeting.cut:]]
    try:
        simulate_day(board, agents, roads, planned, steps)
    except InvalidPlan:
        return None
    return planned
