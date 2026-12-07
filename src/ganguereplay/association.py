"""One-to-one assignments inside spatial gates. Costs are centre distances."""
from collections import defaultdict


def _minimum_columns(costs):
    """Rectangular Hungarian assignment with at least as many columns as rows."""
    nr, nc = len(costs), len(costs[0])
    row_price = [0.0] * (nr + 1)
    col_price = [0.0] * (nc + 1)
    owner = [0] * (nc + 1)
    parent = [0] * (nc + 1)
    for row in range(1, nr + 1):
        owner[0] = row
        slack = [float("inf")] * (nc + 1)
        seen = [False] * (nc + 1)
        col = 0
        while owner[col]:
            seen[col] = True
            current = owner[col]
            delta, next_col = float("inf"), 0
            for j in range(1, nc + 1):
                if seen[j]:
                    continue
                reduced = costs[current - 1][j - 1] - row_price[current] - col_price[j]
                if reduced < slack[j]:
                    slack[j], parent[j] = reduced, col
                if slack[j] < delta:
                    delta, next_col = slack[j], j
            for j in range(nc + 1):
                if seen[j]:
                    row_price[owner[j]] += delta
                    col_price[j] -= delta
                else:
                    slack[j] -= delta
            col = next_col
        while col:
            prev = parent[col]
            owner[col] = owner[prev]
            col = prev
    return [(owner[j] - 1, j - 1) for j in range(1, nc + 1) if owner[j]]


def match_edges(edges, gate, method):
    """Return (track id, box index) pairs. Edges carry (distance, track, box)."""
    if method == "greedy":
        used_tracks, used_boxes, pairs = set(), set(), []
        for _, track, box in sorted(edges):
            if track not in used_tracks and box not in used_boxes:
                pairs.append((track, box))
                used_tracks.add(track)
                used_boxes.add(box)
        return pairs
    if method != "optimal":
        raise ValueError(f"unknown association method {method}")
    neighbors = defaultdict(dict)
    box_tracks = defaultdict(list)
    for distance, track, box in edges:
        neighbors[track][box] = distance / gate
        box_tracks[box].append(track)
    seen, pairs = set(), []
    for root in sorted(neighbors):
        if root in seen:
            continue
        stack, tracks, boxes = [root], [], set()
        seen.add(root)
        while stack:
            track = stack.pop()
            tracks.append(track)
            for box in neighbors[track]:
                if box in boxes:
                    continue
                boxes.add(box)
                for other in box_tracks[box]:
                    if other not in seen:
                        seen.add(other)
                        stack.append(other)
        if len(tracks) == 1:
            best = min(boxes, key=lambda b: (neighbors[root][b], b))
            pairs.append((root, best))
            continue
        tracks.sort()
        box_ids = sorted(boxes)
        # Every real cost is at most one. Losing a real match costs more
        # than the entire possible saving on all other real edges.
        penalty = len(tracks) + 1
        costs = [[neighbors[t].get(b, 2 * penalty) for b in box_ids] +
                 [penalty] * len(tracks) for t in tracks]
        for i, j in _minimum_columns(costs):
            if j < len(box_ids):
                pairs.append((tracks[i], box_ids[j]))
    return sorted(pairs)
