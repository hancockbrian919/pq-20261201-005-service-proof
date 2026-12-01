import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from reviewguard.cli import operate
from reviewguard.contract import encode, fingerprint
from reviewguard.ledger import Desk
from reviewguard.publication import verify
from reviewguard.rules import DEFAULT
from tests.legacy_v1 import SCHEMA_V1


class MigrationTests(unittest.TestCase):
    def _build_v1(self, root):
        # 用历史 v1 DDL 造一个含已核评价、未核意见、评分发布件的真实旧库。
        path = root / "ledger.sqlite"
        db = sqlite3.connect(path)
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript(SCHEMA_V1)
        db.executemany("INSERT INTO shops VALUES (?,?,?)",
                       [("tea", "merchant-a", "茶馆"), ("bread", "merchant-b", "面包房")])
        db.executemany("INSERT INTO members VALUES (?,?,?,?,1)", [
            ("admin", "trust-desk", "admin", None),
            ("order-feed", "fulfillment", "intake", None),
            ("review-feed", "community", "intake", None),
            ("auditor", "accounting", "auditor", None),
        ])
        db.execute("INSERT INTO policies VALUES (?,?,?)",
                   (1, encode(DEFAULT), 10000))
        # 一条已核履约与评价。
        db.execute("INSERT INTO deliveries VALUES (?,?,?,?,?,?,?,?)",
                   ("p1", "tea", "c1", "visit", 9900, 9950, "order-feed", "confirmed"))
        review1 = {"id": "rv1", "shop": "tea", "delivery": "p1", "customer": "c1", "service": "visit",
                   "stars": 5, "comment": "已核评价", "observed": 10000}
        db.execute("INSERT INTO reviews VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                   ("rv1", "tea", "p1", "c1", "visit", 5, "已核评价", 10000, 10000,
                    "review-feed", fingerprint(review1)))
        # 一条无凭据的未核意见。
        review2 = {"id": "rv2", "shop": "tea", "delivery": None, "customer": "c2", "service": "visit",
                   "stars": 2, "comment": "未核意见", "observed": 10000}
        db.execute("INSERT INTO reviews VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                   ("rv2", "tea", None, "c2", "visit", 2, "未核意见", 10000, 10000,
                    "review-feed", fingerprint(review2)))
        evidence1 = {"review": "rv1", "shop": "tea", "policy": 1, "purchase": "verified",
                     "related": [], "signals": [], "requires_review": False}
        evidence2 = {"review": "rv2", "shop": "tea", "policy": 1, "purchase": "missing",
                     "related": [], "signals": ["missing"], "requires_review": True}
        db.execute("INSERT INTO assessments(id,review,policy,checked,evidence,digest) VALUES (?,?,?,?,?,?)",
                   (1, "rv1", 1, 10000, encode(evidence1), fingerprint(evidence1)))
        db.execute("INSERT INTO assessments(id,review,policy,checked,evidence,digest) VALUES (?,?,?,?,?,?)",
                   (2, "rv2", 1, 10000, encode(evidence2), fingerprint(evidence2)))
        db.execute("INSERT INTO effects VALUES (?,?,?,?,?,?,?)",
                   ("rv1", 4, 5, "purchase-verified", 10000, 1, 1))
        db.execute("INSERT INTO effects VALUES (?,?,?,?,?,?,?)",
                   ("rv2", 1, 2, "purchase-unverified", 10000, 1, 1))
        db.execute("""INSERT INTO score_events(seq,shop,review,before_weight,after_weight,stars,reason,recorded,version,policy)
                      VALUES (?,?,?,?,?,?,?,?,?,?)""",
                   (1, "tea", "rv1", 0, 4, 5, "purchase-verified", 10000, 1, 1))
        db.execute("""INSERT INTO score_events(seq,shop,review,before_weight,after_weight,stars,reason,recorded,version,policy)
                      VALUES (?,?,?,?,?,?,?,?,?,?)""",
                   (2, "tea", "rv2", 0, 1, 2, "purchase-unverified", 10000, 1, 1))
        score = {"weighted": 22, "weight": 5, "revisions": 2, "counted_reviews": 2, "rating": "4.40"}
        release = {"format": 1, "id": "rel", "shop": "tea", "previous": None,
                   "cursor": 2, "recorded": 10010, "score": score}
        db.execute("INSERT INTO releases VALUES (?,?,?,?,?,?,?)",
                   ("rel", "tea", None, 2, 10010, fingerprint(release), encode(release)))
        record = {"at": 10000, "actor": "admin", "action": "init", "subject": "desk", "detail": {}}
        # v1 时代的更正档案（body 没有 service 字段）；先撤销再恢复，使迁移时凭据仍为 confirmed。
        db.execute("INSERT INTO delivery_corrections (id,delivery,state,actor,recorded,body) VALUES (?,?,?,?,?,?)",
                   ("corr-old-1", "p1", "revoked", "order-feed", 9970,
                    encode({"delivery": "p1", "state": "revoked", "reason": "v1 撤销"})))
        db.execute("UPDATE deliveries SET state='revoked' WHERE id='p1'")
        db.execute("INSERT INTO delivery_corrections (id,delivery,state,actor,recorded,body) VALUES (?,?,?,?,?,?)",
                   ("corr-old-2", "p1", "confirmed", "order-feed", 9980,
                    encode({"delivery": "p1", "state": "confirmed", "reason": "v1 恢复"})))
        db.execute("UPDATE deliveries SET state='confirmed' WHERE id='p1'")
        db.execute("INSERT INTO journal VALUES (?,?,?,?)",
                   (1, "0" * 64, encode(record), fingerprint({"seq": 1, "prior": "0" * 64, "record": record})))
        db.commit()
        db.close()
        os.chmod(path, 0o600)
        return fingerprint(release)

    def test_v1_database_migrates_without_creating_verified_eligibility(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "desk"
            root.mkdir(mode=0o700)
            release_digest = self._build_v1(root)
            desk = Desk(root)
            self.assertEqual(desk.scalar("PRAGMA user_version"), 2)
            self.assertEqual(desk.rows("PRAGMA foreign_key_check"), [])
            # 既有评价、计分、发布件、流水逐条不变。
            reviews = desk.rows("SELECT id,delivery,service,weight FROM reviews JOIN effects ON effects.review=reviews.id ORDER BY id")
            self.assertEqual([(r["id"], r["delivery"], r["service"], r["weight"]) for r in reviews],
                             [("rv1", "p1", "visit", 4), ("rv2", None, "visit", 1)])
            self.assertEqual(desk.scalar("SELECT COUNT(*) FROM score_events"), 2)
            self.assertEqual(desk.scalar("SELECT digest FROM releases"), release_digest)
            # 关键：迁移没有把未核意见变成已核，也没有给旧凭据新增任何分项。
            self.assertEqual(desk.scalar("SELECT COUNT(*) FROM deliveries"), 1)
            purchase1 = json.loads(desk.row(
                "SELECT evidence FROM assessments WHERE review='rv1'")["evidence"])["purchase"]
            purchase2 = json.loads(desk.row(
                "SELECT evidence FROM assessments WHERE review='rv2'")["evidence"])["purchase"]
            self.assertEqual(purchase1, "verified")
            self.assertEqual(purchase2, "missing")
            # 旧发布件仍可用当时事实独立验真。
            exported = operate(desk, "auditor", "export-score", {"id": "rel"}, 10020)
            result = verify({"envelope": exported, "expected": release_digest, "shop": "tea"})
            self.assertEqual(result["score"]["counted_reviews"], 2)
            check = operate(desk, "auditor", "verify-shop", {"shop": "tea"}, 10020)
            self.assertTrue(check["valid"])
            self.assertTrue(operate(desk, "auditor", "inspect-evidence", {"shop": "tea"}, 10020)["valid"])
            # v1 更正档案（无 service 字段）迁移后仍可按分项回查，且不会触发账实告警。
            history = operate(desk, "auditor", "delivery-history",
                              {"delivery": "p1", "service": "visit"}, 10020)
            self.assertEqual([item["id"] for item in history["corrections"]],
                             ["corr-old-1", "corr-old-2"])
            # 迁移后即可使用新的多分项能力：同一旧凭据补登另一服务（新事实，非凭空资格）。
            operate(desk, "order-feed", "register-delivery", {
                "id": "p1", "shop": "tea", "customer": "c1", "service": "craft", "completed": 10020,
            }, 10030)
            added = operate(desk, "review-feed", "receive-review", {
                "id": "rv3", "shop": "tea", "customer": "c1", "service": "craft", "stars": 4,
                "comment": "迁移后的新分项评价", "observed": 10030, "delivery": "p1",
            }, 10030)
            self.assertEqual(added["weight"], 4)
            desk.db.close()


if __name__ == "__main__":
    unittest.main()
