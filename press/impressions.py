from press.receipts import build_receipt, encode_receipt, find_order_receipt
from press.station_store import list_impressions, read_load, read_loaded_orders, station_write, write_impression
from workbench import Problem


def press_order(db, load_id, order_id):
    with station_write(db):
        load = read_load(db, load_id)
        if load is None:
            raise Problem(409, '本台无匹配装载', load_id=load_id)
        orders = read_loaded_orders(db, load_id)
        order = next((candidate for candidate in orders if candidate['order_id'] == order_id), None)
        if order is None:
            raise Problem(409, '原单不属所选装载', load_id=load_id, order_id=order_id)
        existing = find_order_receipt(db, load_id, order_id)
        if existing is not None:
            return existing
        count = len(list_impressions(db, load_id))
        if count >= len(orders) or orders[count]['order_id'] != order_id:
            expected = orders[count]['order_id'] if count < len(orders) else None
            raise Problem(409, '须按原版序压印', order_id=order_id, next_order=expected)
        receipt = build_receipt(load, order, count + 1)
        write_impression(db, encode_receipt(receipt))
        return receipt
