"""保存可撤回的单条评价权重及其不可变变化序列。"""
from . import assess, rules
from .contract import require, score


def apply(desk, review, at, weight, reason, policy=None):
    if policy is None:
        policy = rules.latest(desk, at)["revision"]
    previous = desk.row("SELECT * FROM effects WHERE review=?", review["id"])
    before = previous["weight"] if previous else 0
    if previous:
        require(previous["changed"] <= at, "time", "评价处置时点不能倒退")
        if (before, previous["reason"], previous["policy"]) == (weight, reason, policy):
            return previous
    version = previous["version"] + 1 if previous else 1
    desk.change("""
        INSERT INTO effects VALUES(?,?,?,?,?,?,?)
        ON CONFLICT(review) DO UPDATE SET weight=excluded.weight,reason=excluded.reason,
        changed=excluded.changed,version=excluded.version,policy=excluded.policy
        """, review["id"], weight, review["stars"], reason, at, version, policy)
    desk.change("""
        INSERT INTO score_events(shop,review,before_weight,after_weight,stars,reason,recorded,version,policy)
        VALUES (?,?,?,?,?,?,?,?,?)
        """, review["shop"], review["id"], before, weight, review["stars"], reason, at, version, policy)
    return {"review": review["id"], "weight": weight, "stars": review["stars"],
            "reason": reason, "changed": at, "version": version, "policy": policy}


def normal(desk, row, evidence, rule, at):
    verified = evidence["purchase"] == "verified"
    if verified and row["delivery"] is not None:
        # 计分层面兜底：同一订单分项在任一时点至多一条已核贡献，未核意见不得挤占或重复已核资格。
        holder = desk.scalar("""
            SELECT r.id FROM reviews r JOIN effects e ON e.review=r.id
            WHERE r.delivery=? AND r.service=? AND r.id<>? AND e.reason='purchase-verified'
            LIMIT 1
        """, row["delivery"], row["service"], row["id"])
        require(holder is None, "duplicate", "该订单服务分项已有另一条核验通过的计分贡献")
    weight = rule["proof_weight"] if verified else rule["unverified_weight"]
    return apply(desk, row, at, weight, "purchase-verified" if verified else "purchase-unverified", rule["revision"])


def projection(desk, shop, cursor):
    data = desk.row("""
        SELECT COALESCE(SUM((after_weight-before_weight)*stars),0) AS weighted,
            COALESCE(SUM(after_weight-before_weight),0) AS weight,
            COUNT(*) AS revisions
        FROM score_events WHERE shop=? AND seq<=?
        """, shop, cursor)
    counted = desk.scalar("""
        SELECT COUNT(*) FROM (
            SELECT review,SUM(after_weight-before_weight) AS net
            FROM score_events WHERE shop=? AND seq<=? GROUP BY review HAVING net>0
        )
        """, shop, cursor)
    return {**data, "counted_reviews": counted, "rating": score(data["weighted"], data["weight"])}
