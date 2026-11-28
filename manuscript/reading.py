from dataclasses import dataclass

from manuscript.sources import read_source
from workbench import Problem, text


@dataclass(frozen=True)
class ReadingLine:
    number: int
    source_id: str
    text: str


def validate_reading(db, raw):
    if not isinstance(raw, list) or not raw:
        raise Problem(422, '至少需要一行正文')
    result = []
    for number, line in enumerate(raw, 1):
        if not isinstance(line, dict):
            raise Problem(422, '正文行须为对象', line=number)
        source_id = text(line.get('source_id'), '来源号')
        read_source(db, source_id)
        value = line.get('text')
        text(value, '正文')
        result.append(ReadingLine(number, source_id, value))
    return result
