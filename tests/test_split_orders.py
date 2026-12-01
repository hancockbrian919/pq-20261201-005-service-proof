import unittest

from reviewguard.contract import Rejected
from tests.support import World


class SplitOrderTests(unittest.TestCase):
    def setUp(self):
        self.world = World(self)
        self.at = self.world.at
        self.order = "order-combo"

    def _line(self, service, completed):
        return {"id": self.order, "shop": "tea", "customer": "visitor-7",
                "service": service, "completed": completed}

    def _register_two_lines(self):
        w = self.world
        w.do("order-feed", "register-delivery", self._line("guide", self.at - 100))
        # 手作是预约的未来时点，登记时履约尚未完成。
        w.do("order-feed", "register-delivery", self._line("craft", self.at + 86400))

    def _review(self, id_value, service, **overrides):
        data = {"id": id_value, "shop": "tea", "customer": "visitor-7",
                "service": service, "stars": 4, "comment": "服务体验",
                "observed": self.at, "delivery": self.order}
        return {**data, **overrides}

    def test_one_order_carries_two_independent_verified_services(self):
        w = self.world
        self._register_two_lines()
        guide = w.do("review-feed", "receive-review",
                     self._review("rv-guide", "guide", stars=5, comment="讲解清楚"))
        # 未完成分项只能形成未核普通意见（权重取未核口径），不取得已核身份。
        craft = w.do("review-feed", "receive-review",
                     self._review("rv-craft", "craft", stars=3, comment="期待手作"))
        self.assertEqual(guide["weight"], 4)
        self.assertEqual(craft["weight"], 1)
        score = w.do("auditor", "score", {"shop": "tea"})
        self.assertEqual(score["counted_reviews"], 2)
        self.assertEqual(score["weight"], 5)
        queue = w.do("investigator", "review-queue", {"shop": "tea"})
        craft_state = next(item for item in queue["items"] if item["review"] == "rv-craft")
        self.assertEqual(craft_state["purchase"], "pending")
        self.assertEqual(craft_state["state"], "clear")
        guide_state = next(item for item in queue["items"] if item["review"] == "rv-guide")
        self.assertEqual(guide_state["purchase"], "verified")

    def test_same_line_cannot_repeat_verified_scoring_but_second_line_can(self):
        w = self.world
        self._register_two_lines()
        w.do("review-feed", "receive-review", self._review("rv-guide", "guide"))
        # 同一分项的第二条已核评价被拒，防止同一贡献反复计分。
        w.reject("duplicate", "review-feed", "receive-review",
                 self._review("rv-guide-again", "guide", stars=2))
        # 同订单的另一分项独立受理。
        other = w.do("review-feed", "receive-review", self._review("rv-craft", "craft"))
        self.assertEqual(other["weight"], 1)

    def test_order_lines_must_share_shop_and_customer(self):
        w = self.world
        self._register_two_lines()
        w.reject("conflict", "order-feed", "register-delivery",
                 {**self._line("other", self.at), "shop": "bread"})
        w.reject("conflict", "order-feed", "register-delivery",
                 {**self._line("other", self.at), "customer": "someone-else"})
        # 同一分项原样重放是幂等的。
        replay = w.do("order-feed", "register-delivery", self._line("craft", self.at + 86400))
        self.assertTrue(replay["replayed"])

    def test_unknown_or_unclaimed_line_is_hard_rejected_not_silently_unverified(self):
        w = self.world
        self._register_two_lines()
        w.reject("purchase", "review-feed", "receive-review",
                 self._review("rv-x", "ghost"))
        w.reject("purchase", "review-feed", "receive-review",
                 {**self._review("rv-y", "craft"), "delivery": "no-such-order"})

    def test_completion_confirmation_opens_single_verified_slot_beside_opinion(self):
        w = self.world
        self._register_two_lines()
        opinion = w.do("review-feed", "receive-review",
                       self._review("rv-craft", "craft", comment="预约时的期待"))
        self.assertEqual(opinion["weight"], 1)
        # 完成前不能重复留普通意见。
        w.reject("duplicate", "review-feed", "receive-review",
                 self._review("rv-craft-opinion-2", "craft"))
        later = self.at + 90000
        w.at = later
        w.do("order-feed", "correct-delivery", {
            "id": "complete-craft", "delivery": self.order, "service": "craft",
            "state": "confirmed", "completed": later - 10, "reason": "手作实际完成签到",
        })
        # 完成前的意见仍是未核，不会因事实补齐而凭空转成已核身份。
        self.assertEqual(w.do("auditor", "show-review", {"review": "rv-craft"})["weight"], 1)
        verified = w.do("review-feed", "receive-review", self._review(
            "rv-craft-verified", "craft", stars=5, comment="完成后的实际评价", observed=later))
        self.assertEqual(verified["weight"], 4)
        # 已核资格每分项只有一个。
        w.reject("duplicate", "review-feed", "receive-review",
                 self._review("rv-craft-more", "craft", stars=2, observed=later))

    def test_correcting_one_line_leaves_other_line_contribution_untouched(self):
        w = self.world
        self._register_two_lines()
        w.do("review-feed", "receive-review", self._review("rv-guide", "guide", stars=5))
        w.do("review-feed", "receive-review", self._review("rv-craft", "craft"))
        later = self.at + 50
        w.at = later
        w.do("order-feed", "correct-delivery", {
            "id": "revoke-guide", "delivery": self.order, "service": "guide",
            "state": "revoked", "reason": "讲解未实际到场",
        })
        guide = w.do("auditor", "show-review", {"review": "rv-guide"})
        craft = w.do("auditor", "show-review", {"review": "rv-craft"})
        self.assertEqual((guide["weight"], guide["reason"]), (1, "purchase-unverified"))
        self.assertEqual((craft["weight"], craft["reason"]), (1, "purchase-unverified"))
        # 仅讲解分项进入更正历史；多分项回查须指定 service。
        w.reject("format", "auditor", "delivery-history", {"delivery": self.order})
        history = w.do("auditor", "delivery-history",
                       {"delivery": self.order, "service": "guide"})
        self.assertEqual([item["id"] for item in history["corrections"]], ["revoke-guide"])
        self.assertEqual(history["review"], "rv-guide")
        craft_history = w.do("auditor", "delivery-history",
                             {"delivery": self.order, "service": "craft"})
        self.assertEqual(craft_history["corrections"], [])

    def test_reconfirm_line_immediately_restores_its_verified_weight(self):
        w = self.world
        w.do("order-feed", "register-delivery", self._line("guide", self.at - 100))
        w.do("review-feed", "receive-review", self._review("rv-guide", "guide", stars=5))
        w.at = self.at + 10
        w.do("order-feed", "correct-delivery", {
            "id": "revoke", "delivery": self.order, "service": "guide",
            "state": "revoked", "reason": "事实存疑",
        })
        self.assertEqual(w.do("auditor", "show-review", {"review": "rv-guide"})["weight"], 1)
        w.at += 10
        w.do("order-feed", "correct-delivery", {
            "id": "restore", "delivery": self.order, "service": "guide",
            "state": "confirmed", "reason": "补录到场签到",
        })
        self.assertEqual(w.do("auditor", "show-review", {"review": "rv-guide"})["weight"], 4)
