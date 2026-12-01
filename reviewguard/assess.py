"""依据独立消费事实和有界观测生成可解释的复核线索。"""
import json
import unicodedata

from . import rules
from .contract import encode, fields, fingerprint, key, number, require


def normalized_comment(value):
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(normalized.split())


def find_line(desk, delivery_id, service):
    return desk.row("SELECT * FROM deliveries WHERE id=? AND service=?", delivery_id, service)


def get_line(desk, delivery_id, service):
    return desk.find("SELECT * FROM deliveries WHERE id=? AND service=?",
                     (delivery_id, service), "订单履约分项")


def purchase(desk, review, rule):
    if review["delivery"] is None:
        return "missing"
    item = find_line(desk, review["delivery"], review["service"])
    if item is None:
        return "unconfirmed"
    if (item["shop"], item["customer"]) != (review["shop"], review["customer"]):
        return "mismatch"
    if review["observed"] < item["completed"]:
        # 分项已登记但履约尚未完成：可留普通意见，待事实成立后重核才能按已核身份计分。
        return "pending"
    if item["state"] != "confirmed":
        return "unconfirmed"
    if not 0 <= review["observed"] - item["completed"] < rule["purchase_window"]:
        return "outside-window"
    return "verified"


def _related(desk, review, rule, at):
    width = rule["cohort_window"]
    rows = desk.rows("""
        SELECT * FROM reviews WHERE shop=? AND observed>=? AND observed<=? AND recorded<=?
        ORDER BY observed,id
        """, review["shop"], review["observed"] - width + 1, review["observed"] + width - 1, at)
    target = normalized_comment(review["comment"])
    return [item["id"] for item in rows
            if item["id"] != review["id"] and normalized_comment(item["comment"]) == target]


def evaluate(desk, review, rule, at):
    verified = purchase(desk, review, rule)
    related = _related(desk, review, rule, at)
    signals = []
    # pending 是已登记但未完成分项的普通意见：事实未成立，不按异常线索立案，待履约完成后重核即可。
    if verified != "verified" and verified != "pending":
        signals.append(verified)
    if len(related) + 1 >= rule["cohort_minimum"]:
        signals.append("similar-evidence")
    return {
        "review": review["id"], "shop": review["shop"], "policy": rule["revision"],
        "purchase": verified, "related": related if "similar-evidence" in signals else [],
        "signals": signals, "requires_review": bool(signals),
    }


def save(desk, review, rule, at):
    evidence = evaluate(desk, review, rule, at)
    stamp = fingerprint(evidence)
    prior = latest(desk, review["id"])
    if prior and prior["digest"] == stamp:
        return prior
    require(prior is None or prior["checked"] <= at, "time", "扫描时点不能倒退")
    row = desk.db.execute("""
        INSERT INTO assessments(review,policy,checked,evidence,digest) VALUES(?,?,?,?,?)
        """, (review["id"], rule["revision"], at, encode(evidence), stamp))
    return {"id": row.lastrowid, "review": review["id"], "policy": rule["revision"],
            "checked": at, "evidence": encode(evidence), "digest": stamp}


def latest(desk, review):
    return desk.row("SELECT * FROM assessments WHERE review=? ORDER BY id DESC LIMIT 1", review)


def _load(desk, actor, id_value):
    row = desk.find("SELECT * FROM reviews WHERE id=?", (key(id_value, "评价"),), "评价")
    actor.scope(row["shop"])
    return row


def rescan(desk, actor, at, body):
    fields(body, ("review",))
    row = _load(desk, actor, body["review"])
    require(at >= row["recorded"], "time", "扫描不能早于收件")
    found = save(desk, row, rules.latest(desk, at), at)
    desk.event(actor, at, "rescan-review", row["id"], assessment=found["id"])
    return _public(found)


def _public(row):
    return {**row, "evidence": json.loads(row["evidence"])}


def history(desk, actor, _at, body):
    fields(body, ("review",), ("after", "limit"))
    row = _load(desk, actor, body["review"])
    after = number(body.get("after", 0), "扫描游标")
    limit = number(body.get("limit", 20), "页长", 1, 100)
    rows = desk.rows("SELECT * FROM assessments WHERE review=? AND id>? ORDER BY id LIMIT ?",
                     row["id"], after, limit + 1)
    return {"items": [_public(item) for item in rows[:limit]],
            "next": rows[limit-1]["id"] if len(rows) > limit else None}
