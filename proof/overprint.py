from collections import defaultdict
from dataclasses import dataclass


@dataclass(frozen=True)
class ProofCell:
    row: int
    col: int
    layers: list[dict]


def compose_overprint(paper, plates, placed):
    origins = defaultdict(list)
    for dot in placed:
        origins[dot.row, dot.col, dot.plate_id].append({
            'source_id': dot.source_id, 'line': dot.line, 'original': dot.original,
        })
    result = []
    for row in range(paper.height):
        for col in range(paper.width):
            layers = []
            for plate in plates:
                plate_id = plate['plate_id']
                layer_origins = origins.get((row, col, plate_id))
                if layer_origins:
                    layers.append({'plate_id': plate_id, 'origins': layer_origins})
            result.append(ProofCell(row, col, layers))
    return result
