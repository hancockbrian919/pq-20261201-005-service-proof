"""受理本地履约凭据和评价，限制跨商家、跨订单及同分项重复记账。"""
import json

from . import assess, effects, rules
from .contract import array, choice, encode, fields, fingerprint, key, number, require, text


def delivery(desk, actor, at, body):
    fields(body, ("id", "shop", "customer", "service", "completed"))
    id_value = key(body["id"], "消费凭据")
    service = key(body["service"], "服务代号")
    shop = desk.shop(body["shop"])
    actor.scope(shop["id"])
    actor.independent(shop["organization"])
    fact = {
        "shop": shop["id"], "customer": key(body["customer"], "消费者代号"),
        # 履约时刻可以是预约的未来时点；尚未完成的分项只能支撑未核普通意见。
        "service": service, "completed": number(body["completed"], "履约时刻", 0, 2**53 - 1),
    }
    # 同一消费凭据（订单）可含多个独立服务分项，但分项间的商家和消费者必须一致。
    siblings = desk.rows("SELECT * FROM deliveries WHERE id=?", id_value)
    for other in siblings:
        require((other["shop"], other["customer"]) == (fact["shop"], fact["customer"]),
                "conflict", "同一消费凭据编号已被绑定给其他商家或消费者")
    existing = assess.find_line(desk, id_value, service)
    if existing:
        require(existing["source"] == actor.id and all(existing[k] == v for k, v in fact.items()),
                "conflict", "同一消费凭据编号已被绑定")
        return {"id": id_value, "service": service, "state": existing["state"], "replayed": True}
    desk.change("INSERT INTO deliveries VALUES (?,?,?,?,?,?,?,?)", id_value, service, fact["shop"],
                fact["customer"], fact["completed"], at, actor.id, "confirmed")
    desk.event(actor, at, "register-delivery", id_value, shop=fact["shop"], service=service)
    return {"id": id_value, "service": service, "state": "confirmed", "replayed": False}


def _normalize_review(body, at):
    fields(body, ("id", "shop", "customer", "service", "stars", "comment", "observed"), ("delivery",))
    return {
        "id": key(body["id"], "评价"),
        "shop": key(body["shop"], "商家"),
        "customer": key(body["customer"], "消费者代号"),
        "service": key(body["service"], "服务代号"),
        "stars": number(body["stars"], "星级", 1, 5),
        "comment": text(body["comment"], "评价", 2000),
        "observed": number(body["observed"], "评价时点", 0, at),
        "delivery": key(body["delivery"], "消费凭据") if body.get("delivery") is not None else None,
    }


def _line_reviews(desk, review):
    return desk.rows("SELECT * FROM reviews WHERE delivery=? AND service=? AND id<>?",
                     review["delivery"], review["service"], review["id"])


def _validate_purchase(desk, review, rule):
    if review["delivery"] is None:
        return
    status = assess.purchase(desk, review, rule)
    # 身份、商家或服务对不上属于冒绑，直接拒收；事实状态和时点不足只降为未核意见。
    require(status not in ("unconfirmed", "mismatch"), "purchase",
            "消费凭据的身份、商家或服务与评价不符")
    require(status != "outside-window", "purchase",
            "消费凭据的状态或时限与评价不符")
    siblings = _line_reviews(desk, review)
    if status == "verified":
        # 一个订单分项只能有一条确切核验过的已核贡献，防止同一分项反复计分。
        require(not any(assess.purchase(desk, other, rule) == "verified" for other in siblings),
                "duplicate", "该订单服务分项已有核验通过的评价")
    else:
        # 未完成（或未确认）分项只保留普通意见通道，每分项一条，避免未核意见刷分。
        require(not any(assess.purchase(desk, other, rule) != "verified" for other in siblings),
                "duplicate", "该订单服务分项已登记普通意见")


def _receive(desk, actor, at, review, rule):
    actor.scope(review["shop"])
    merchant = desk.shop(review["shop"])
    actor.independent(merchant["organization"])
    stamp = fingerprint(review)
    existing = desk.row("SELECT * FROM reviews WHERE id=?", review["id"])
    if existing:
        require(existing["fingerprint"] == stamp and existing["origin"] == actor.id, "conflict", "评价不能按原编号换内容或来源")
        return {"id": review["id"], "replayed": True, "shop": review["shop"], "fingerprint": stamp}
    _validate_purchase(desk, review, rule)
    desk.change("""
        INSERT INTO reviews(id,shop,delivery,service,customer,stars,comment,observed,recorded,origin,fingerprint)
        VALUES (?,?,?,?,?,?,?,?,?,?,?)
        """, review["id"], review["shop"], review["delivery"], review["service"],
                review["customer"], review["stars"], review["comment"], review["observed"],
                at, actor.id, stamp)
    desk.event(actor, at, "receive-review", review["id"], shop=review["shop"], fingerprint=stamp)
    return {"id": review["id"], "replayed": False, "shop": review["shop"], "fingerprint": stamp}


def _review(desk, id_value):
    return desk.find("SELECT * FROM reviews WHERE id=?", (key(id_value, "评价"),), "评价")


def _finish(desk, result, at, rule):
    row = _review(desk, result["id"])
    if not result["replayed"]:
        found = assess.save(desk, row, rule, at)
        impact = effects.normal(desk, row, json.loads(found["evidence"]), rule, at)
    else:
        found = assess.latest(desk, row["id"])
        impact = desk.row("SELECT * FROM effects WHERE review=?", row["id"])
    return {**result, "assessment": found["id"], "weight": impact["weight"]}


def receive(desk, actor, at, body):
    policy = rules.latest(desk, at)
    item = _normalize_review(body, at)
    return _finish(desk, _receive(desk, actor, at, item, policy), at, policy)


def receive_batch(desk, actor, at, body):
    fields(body, ("id", "reviews"))
    id_value = key(body["id"], "批次")
    reviews = [_normalize_review(item, at) for item in array(body["reviews"], "评价来件", 1, 200)]
    ids = {item["id"] for item in reviews}
    require(len(ids) == len(reviews), "duplicate", "批次内评价编号重复")
    reviews.sort(key=lambda item: item["id"])
    digest = fingerprint(reviews)
    prior = desk.row("SELECT * FROM batches WHERE id=?", id_value)
    if prior:
        require(prior["actor"] == actor.id and prior["digest"] == digest, "conflict", "批次已绑定另一来件")
        return {**json.loads(prior["result"]), "replayed": True}
    rule = rules.latest(desk, at)
    accepted = [_receive(desk, actor, at, row, rule) for row in reviews]
    results = [_finish(desk, row, at, rule) for row in accepted]
    result = {"id": id_value, "digest": digest, "items": results}
    desk.change("INSERT INTO batches VALUES (?,?,?,?)", id_value, actor.id, digest, encode(result))
    desk.event(actor, at, "receive-batch", id_value, count=len(results), digest=digest)
    return {**result, "replayed": False}


def correct_delivery(desk, actor, at, body):
    fields(body, ("id", "delivery", "service", "state", "reason"), ("completed",))
    id_value = key(body["id"], "更正")
    delivery_id = key(body["delivery"], "履约凭据")
    service = key(body["service"], "服务代号")
    item = assess.get_line(desk, delivery_id, service)
    actor.scope(item["shop"])
    actor.independent(desk.shop(item["shop"])["organization"])
    state = choice(body["state"], ("revoked", "confirmed"), "履约事实")
    reason = text(body["reason"], "更正依据")
    completed = (number(body["completed"], "实际履约时刻", 0, at) if "completed" in body else item["completed"])
    snapshot = {"delivery": delivery_id, "service": service, "state": state,
                "completed": completed, "reason": reason}
    former = desk.row("SELECT * FROM delivery_corrections WHERE id=?", id_value)
    if former:
        require(former["actor"] == actor.id and former["body"] == encode(snapshot),
                "conflict", "更正编号已绑定其他依据")
        return {"id": id_value, **snapshot, "replayed": True}
    prior_at = desk.scalar("SELECT MAX(recorded) FROM delivery_corrections WHERE delivery=? AND service=?",
                           delivery_id, service)
    require(at >= (item["recorded"] if prior_at is None else prior_at), "time", "更正时点不能倒退")
    require(state != item["state"] or completed != item["completed"],
            "decision", "来件没有改变履约凭据的状态或履约时刻")
    desk.change("INSERT INTO delivery_corrections VALUES (?,?,?,?,?,?,?)",
                id_value, delivery_id, service, state, actor.id, at, encode(snapshot))
    desk.change("UPDATE deliveries SET state=?,completed=? WHERE id=? AND service=?",
                state, completed, delivery_id, service)
    # 同一分项可能并存完成前的普通意见与完成后的已核评价，事实更正须分别重核每一条贡献。
    line_reviews = desk.rows("SELECT * FROM reviews WHERE delivery=? AND service=?",
                             delivery_id, service)
    rule = rules.latest(desk, at)
    for review in line_reviews:
        assessment = assess.save(desk, review, rule, at)
        effect = desk.find("SELECT reason FROM effects WHERE review=?", (review["id"],), "已计影响")
        # 独立裁决的排除不被事实更正撤销；其余贡献按该分项当前可核验事实立即修正。
        if effect["reason"] != "case-excluded":
            effects.normal(desk, review, json.loads(assessment["evidence"]), rule, at)
    desk.event(actor, at, "correct-delivery", id_value, shop=item["shop"],
               delivery=delivery_id, service=service, state=state)
    return {"id": id_value, **snapshot, "replayed": False}


def show_review(desk, actor, _at, body):
    fields(body, ("review",))
    row = _review(desk, body["review"])
    actor.scope(row["shop"])
    effect = desk.find("SELECT * FROM effects WHERE review=?", (row["id"],), "已计影响")
    result = {k: row[k] for k in ("id", "shop", "service", "stars", "observed", "recorded", "fingerprint")}
    return {**result, "weight": effect["weight"], "reason": effect["reason"]}
