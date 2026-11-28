from dataclasses import asdict

from acceptance.archive import find_seal_for_issue, save_seal
from acceptance.intake import get_status
from dispatch.ledger import issue_approval, read_issue, read_issue_orders
from workbench import Problem, transaction


def seal_sheet(db, issue_id):
    with transaction(db, write=True):
        prior = find_seal_for_issue(db, issue_id)
        if prior is not None:
            return prior
        issue = read_issue(db, issue_id)
        coverage = get_status(db, issue_id)
        if not coverage.ready:
            raise Problem(409, '实压原据未齐或实压顺序不符', issue_id=issue_id,
                          missing=coverage.missing, sequence_valid=coverage.sequence_valid)
        approval = issue_approval(db, issue)
        orders = read_issue_orders(db, issue_id)
        return save_seal(db, asdict(issue), asdict(approval), [asdict(order) for order in orders], asdict(coverage))
