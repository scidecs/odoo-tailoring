# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .common import TailorCommon


@tagged("post_install", "-at_install")
class TestPay(TailorCommon):

    def plan(self, rates=(), **vals):
        return self.env["tailor.pay.plan"].create(dict({"name": "Plan", "rate_ids": [(0, 0, r) for r in rates]}, **vals))

    def statement(self, staff, **vals):
        first = self.today.replace(day=1)
        rec = self.env["tailor.pay.statement"].create(dict({"staff_id": staff.id, "date_from": first, "date_to": (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)}, **vals))
        rec.action_calculate()
        return rec

    def earned(self, staff):
        return sum(self.env["tailor.earning"].search([("staff_id", "=", staff.id)]).mapped("amount"))

    def test_rates(self):
        """T38: garment and step first, then garment, then step, then the rest."""
        stitch = [(6, 0, self.stages["Stitching"].ids)]
        plan = self.plan([{"value": 10}, {"stage_ids": stitch, "value": 20}, {"type_ids": [(6, 0, self.suit.ids)], "value": 30},
                          {"type_ids": [(6, 0, self.suit.ids)], "stage_ids": stitch, "pay": "percent", "value": 10}])
        cases = ((self.shirt, "Cutting", 10), (self.shirt, "Stitching", 20), (self.suit, "Cutting", 30), (self.suit, "Stitching", 10))
        for garment_type, stage, value in cases:
            self.assertEqual(plan._rate_for(garment_type, self.stages[stage]).value, value)
        self.asha.plan_id = plan
        self.work(self.order({"type_id": self.suit.id, "quantity": 2}).garment_ids, "Cutting", "Stitching", staff=self.asha)
        self.assertEqual(self.earned(self.asha), 60 + 1000)
        with self.assertRaises(ValidationError):
            self.plan([{"pay": "percent", "value": 150}])

    def test_terms(self):
        """T39: salary, piece, both, and a guaranteed minimum."""
        month = 30000
        for terms, minimum, expected in (("salary", 0, month), ("piece", 0, 100), ("both", 0, month + 100), ("piece", 500, 500)):
            person = self._staff("P %s %s" % (terms, minimum), "tailor", salary=month, plan_id=self.plan([{"value": 50}], terms=terms, minimum=minimum).id)
            self.work(self.order(self.shirt).garment_ids, "Cutting", "Stitching", staff=person)
            with self.subTest(terms=terms, minimum=minimum):
                self.assertEqual(self.statement(person).earned, expected)

    def test_part_month(self):
        first = self.today.replace(day=1)
        person = self._staff("New", "tailor", salary=3000, plan_id=self.plan(terms="salary").id, date_joined=first + timedelta(days=15))
        days = ((first + timedelta(days=32)).replace(day=1) - first).days
        self.assertEqual(self.statement(person).earned, round(3000 * (days - 15) / days, 2))

    def test_commission(self):
        """T40: on what was delivered before tax, taken back with a refund."""
        self.ravi.plan_id = self.plan(terms="salary", sale_percent=2)
        order = self.order(self.shirt, staff_id=self.ravi.id)
        self.make(order.garment_ids)
        order._deliver(order.garment_ids, self.env["tailor.order.line"])
        self.assertEqual(self.earned(self.ravi), 20)
        order._refund(order.garment_ids, 50, "Late")
        self.assertEqual(self.earned(self.ravi), 10)

    def test_statement_advance_and_payment(self):
        """T41: advance off the statement; booked, matched and paid."""
        self.asha.plan_id = self.plan([{"value": 500}])
        self.work(self.order(self.shirt).garment_ids, "Cutting", "Stitching", staff=self.asha)
        self.env(user=self.boss)["tailor.staff.payment"].create({"staff_id": self.asha.id, "amount": 300, "journal_id": self.cash.id}).action_pay()
        statement = self.statement(self.asha)
        self.assertEqual((statement.earned, statement.advances, statement.to_pay), (1000, 300, 700))
        self.env["tailor.pay.statement.line"].create({"statement_id": statement.id, "name": "Festival bonus", "amount": 100})
        statement.action_calculate()
        self.assertEqual(statement.earned, 1100)  # by hand stays, the rest is not doubled
        statement.with_user(self.boss).action_confirm()
        with self.assertRaises(UserError):
            statement.line_ids[0].amount = 5
        statement.action_draft()
        self.assertFalse(statement.move_id)
        statement.action_confirm()
        action = statement.action_pay()
        self.env["tailor.staff.payment"].with_context(**action["context"]).create({"journal_id": self.cash.id}).action_pay()
        self.assertEqual((statement.state, statement.payment_id.amount), ("paid", 800))
        payable = statement.move_id.line_ids.filtered(lambda l: l.account_id.account_type == "liability_payable")
        self.assertEqual((payable.balance, payable.amount_residual), (-1100, 0))
        with self.assertRaises(UserError):
            statement.action_draft()
        with self.assertRaises(ValidationError):
            self.env["tailor.pay.statement"].create({"staff_id": self.asha.id, "date_from": statement.date_from, "date_to": statement.date_from})

    def test_opened_after_statement(self):
        """Work on a confirmed statement that is opened again comes off the next one, once."""
        self.asha.plan_id = self.plan([{"value": 500}])
        garment = self.order(self.shirt).garment_ids
        self.work(garment, "Cutting", staff=self.asha)
        statement = self.statement(self.asha)
        statement.action_confirm()
        cut = garment.task_ids.filtered(lambda t: t.stage_id.name == "Cutting")
        cut.action_reopen()
        self.assertEqual((self.earned(self.asha), statement.earned), (0, 500))
        cut.action_done()
        self.assertEqual(self.earned(self.asha), 500)

    def test_deduction_removed(self):
        garment = self.order(self.shirt).garment_ids
        rec = self.env["tailor.earning"]._deduct(self.asha, garment, 40, "Burnt")
        self.assertEqual(rec.amount, -40)
        rec.with_user(self.boss).action_drop()
        self.assertEqual(self.earned(self.asha), 0)

    def test_split_keeps_pay(self):
        self.asha.plan_id = self.plan([{"value": 33.33}])
        garment = self.order({"type_id": self.shirt.id, "quantity": 7}).garment_ids
        self.work(garment, staff=self.asha)
        before = self.earned(self.asha)
        garment._split(3)
        self.assertAlmostEqual(self.earned(self.asha), before, 2)

    def test_no_plan(self):
        with self.assertRaises(UserError):
            self.statement(self.ravi)
        self.work(self.order(self.shirt).garment_ids, staff=self.ravi)
        self.assertEqual(self.earned(self.ravi), 0)
