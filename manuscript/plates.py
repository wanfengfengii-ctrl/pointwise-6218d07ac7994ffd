from dataclasses import asdict, dataclass
import re

from workbench import Problem, text


@dataclass(frozen=True)
class PlateDot:
    original: list[int]
    target: list[int]
    line: int


@dataclass(frozen=True)
class SourcePlate:
    plate_id: str
    colour: str
    swatch: str
    width: int
    height: int
    dots: list[dict]


def _point(value, plate_id, label):
    if not isinstance(value, list) or len(value) != 2 or any(type(coord) is not int for coord in value):
        raise Problem(422, f'{label}须为两个整数', plate_id=plate_id)
    return value


def _dots(raw, plate_id, width, height, line_count):
    if not isinstance(raw, list):
        raise Problem(422, '须明确提供有墨原格列表，可提交空列表', plate_id=plate_id)
    dots = []
    seen = set()
    for dot in raw:
        if not isinstance(dot, dict):
            raise Problem(422, '原格映射须为对象', plate_id=plate_id)
        original = _point(dot.get('original'), plate_id, '原格')
        target = _point(dot.get('target'), plate_id, '目标格')
        row, col = original
        if not (0 <= row < height and 0 <= col < width):
            raise Problem(422, '有墨原格超出版面', plate_id=plate_id, original=original)
        if (row, col) in seen:
            raise Problem(422, '同一原格只能登记一次', plate_id=plate_id, original=original)
        line = dot.get('line')
        if type(line) is not int or not 1 <= line <= line_count:
            raise Problem(422, '原格须引用本稿正文行', plate_id=plate_id, original=original)
        dots.append(PlateDot(original, target, line))
        seen.add((row, col))
    return [asdict(dot) for dot in sorted(dots, key=lambda item: item.original)]


def validate_plates(raw, reading):
    if not isinstance(raw, list) or len(raw) != 2:
        raise Problem(422, '须按套色顺序提交两张色版')
    plates = []
    defaults = ('#254472', '#963d23')
    for index, plate in enumerate(raw):
        if not isinstance(plate, dict):
            raise Problem(422, '色版须为对象')
        plate_id = text(plate.get('plate_id'), '版号')
        colour = text(plate.get('colour'), '色名')
        swatch = plate.get('swatch', defaults[index])
        if not isinstance(swatch, str) or not re.fullmatch(r'#[a-fA-F0-9]{6}', swatch):
            raise Problem(422, '色样须用六位十六进制颜色', plate_id=plate_id)
        width, height = plate.get('width'), plate.get('height')
        if any(type(size) is not int or size < 1 for size in (width, height)):
            raise Problem(422, '色版宽高须为正整数', plate_id=plate_id)
        dots = _dots(plate.get('dots'), plate_id, width, height, len(reading))
        plates.append(SourcePlate(plate_id, colour, swatch, width, height, dots))
    if plates[0].plate_id == plates[1].plate_id or plates[0].colour == plates[1].colour:
        raise Problem(422, '双色版的版号和色名须各自不同')
    return plates
