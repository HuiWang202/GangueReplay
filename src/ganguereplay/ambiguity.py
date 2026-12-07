"""Maximum distinct credits when each ambiguous contact may add at most one target."""
from collections import deque


def distinct_credit_matching(candidates):
    """Return one maximum matching from event ordinals to eligible new target IDs."""
    assigned, owner = {}, {}
    for start in sorted(candidates):
        # An alternating path to a free target increases the matching by one.
        frontier = deque([start])
        predecessor = {}
        free = None
        while frontier and free is None:
            event = frontier.popleft()
            for target in candidates[event]:
                if target in predecessor:
                    continue
                predecessor[target] = event
                if target not in owner:
                    free = target
                    break
                # Only its currently assigned target can lead back to a given event.
                frontier.append(owner[target])
        while free is not None:
            event = predecessor[free]
            previous = assigned.get(event)
            assigned[event] = free
            owner[free] = event
            free = previous
    return assigned
