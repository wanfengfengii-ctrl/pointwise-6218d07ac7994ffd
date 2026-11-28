from dispatch.ledger import record_issue
from dispatch.sheets import read_sheet_card
from proof.approval import read_approval
from workbench import Problem, transaction


DESKS = {'north': '甲台', 'south': '乙台'}


def issue_sheet(db, approval_id, sheet_id, desk):
    if desk not in DESKS:
        raise Problem(422, '请选择已登记印台', desk=desk)
    with transaction(db, write=True):
        approval = read_approval(db, approval_id)
        sheet = read_sheet_card(db, sheet_id)
        if sheet.paper_id != approval.preview['paper']['paper_id']:
            raise Problem(409, '实纸纸型与批准件不符', sheet_id=sheet_id, approval_id=approval_id)
        if not any(cell['layers'] for cell in approval.preview['cells']):
            raise Problem(422, '双版均无墨，不能领纸', approval_id=approval_id)
        return record_issue(db, approval, sheet_id, desk)
