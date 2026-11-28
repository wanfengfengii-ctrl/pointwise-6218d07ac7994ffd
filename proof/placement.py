from dataclasses import dataclass

from workbench import Problem


@dataclass(frozen=True)
class PlacedDot:
    plate_id: str
    row: int
    col: int
    source_id: str
    line: int
    original: list[int]


def place_plates(revision, paper):
    reading = {line['number']: line for line in revision.lines}
    placed = []
    for plate in revision.plates:
        plate_id = plate['plate_id']
        for dot in plate['dots']:
            row, col = dot['target']
            if not paper.contains(row, col):
                raise Problem(422, '有墨格超出所选纸型', paper_id=paper.paper_id,
                              plate_id=plate_id, target=[row, col], original=dot['original'])
            line = reading[dot['line']]
            placed.append(PlacedDot(plate_id, row, col, line['source_id'], line['number'], dot['original']))
    return placed
