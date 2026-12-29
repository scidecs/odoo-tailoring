# -*- coding: utf-8 -*-
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common import TailorCommon


@tagged("post_install", "-at_install")
class TestAccess(TailorCommon):

    def test_tailor(self):
        """T42: sees garments without prices, own earnings and own confirmed statements."""
        self.asha.plan_id = self.ravi.plan_id = self.env["tailor.pay.plan"].create({"name": "P", "rate_ids": [(0, 0, {"value": 50})]})
        garment = self.order(self.shirt).garment_ids
        tasks = {t.stage_id.name: t for t in garment.task_ids}
        tasks["Cutting"].staff_id = self.asha
        tasks["Stitching"].staff_id = self.ravi
        env = self.env(user=self.worker)
        own = garment.with_user(self.worker)
        own.read(["code", "type_id", "measures", "design_text"])
        for name in ("base_price", "price_total", "net_unit", "fabric_price", "discount"):
            with self.assertRaises(AccessError):
                own.read([name])
        for record in (self.shirt, self.env["tailor.choice"].search([], limit=1)):
            record.with_user(self.worker).read(["name"])
            with self.assertRaises(AccessError):
                record.with_user(self.worker).read(["price"])
        for model in ("tailor.order", "tailor.order.line", "tailor.delivery", "tailor.pay.plan", "account.move"):
            with self.subTest(model=model), self.assertRaises(AccessError):
                env[model].search([]).read()
        self.env["tailor.advance"].sudo().create([{"staff_id": s.id, "date": self.today, "amount": 5} for s in (self.asha, self.ravi)])
        self.assertEqual(env["tailor.advance"].search([]).staff_id, self.asha)
        self.env["tailor.cloth"].create({"client_id": self.client.id, "description": "Not on my work", "metres": 2})
        self.assertFalse(env["tailor.cloth"].search([]))
        tasks["Cutting"].with_user(self.worker).action_done()
        with self.assertRaises(AccessError):
            tasks["Stitching"].with_user(self.worker).action_done()
        with self.assertRaises(AccessError):
            tasks["Cutting"].with_user(self.worker).action_reopen()
        with self.assertRaises(AccessError):
            tasks["Cutting"].with_user(self.worker).read(["rate"])
        tasks["Stitching"].action_done()
        self.assertEqual(env["tailor.earning"].search([]).staff_id, self.asha)
        statement = self.env["tailor.pay.statement"].create({"staff_id": self.asha.id, "date_from": self.today.replace(day=1), "date_to": self.today})
        statement.action_calculate()
        self.assertFalse(env["tailor.pay.statement"].search([]))
        statement.action_confirm()
        env.invalidate_all()
        mine = env["tailor.pay.statement"].search([])
        self.assertEqual((mine, mine.line_ids.amount, mine.to_pay), (statement, 50, 45))
        with self.assertRaises(AccessError):
            mine.line_ids.amount = 5000
        with self.assertRaises(AccessError):
            self.ravi.with_user(self.worker).read(["salary"])

    def test_counter(self):
        env = self.env(user=self.desk)
        for model, vals in (("tailor.pay.plan", {"name": "X"}), ("tailor.garment.type", {"name": "X"}), ("tailor.stage", {"name": "X"}), ("tailor.pay.statement", {"staff_id": self.asha.id}),
                            ("tailor.earning", {"staff_id": self.asha.id, "kind": "piece", "date": self.today, "amount": 900}),
                            ("tailor.advance", {"staff_id": self.asha.id, "date": self.today, "amount": 9}), ("tailor.delivery", {"order_id": self.order(self.shirt).id, "date": self.today})):
            with self.subTest(model=model), self.assertRaises(AccessError):
                env[model].create(vals)
        with self.assertRaises(AccessError):
            self.shirt.with_user(self.desk).price = 1
        with self.assertRaises(AccessError):
            self.asha.with_user(self.desk).read(["salary"])
        with self.assertRaises(AccessError):
            env["tailor.staff.payment"].create({"staff_id": self.asha.id, "amount": 10, "journal_id": self.cash.id}).action_pay()
        task = self.order(self.shirt, user=self.desk).garment_ids.task_ids[:1]
        with self.assertRaises(AccessError):
            task.with_user(self.desk).rate = 5

    def test_counter_sees_only_tailoring_accounts(self):
        partner = self.env["res.partner"].create({"name": "Other"})
        other = self.env["account.move"].create({"move_type": "out_invoice", "partner_id": partner.id, "invoice_line_ids": [(0, 0, {"name": "X", "quantity": 1, "price_unit": 5, "tax_ids": [(5, 0, 0)]})]})
        order = self.order(self.shirt)
        self.make(order.garment_ids)
        invoice = order._deliver(order.garment_ids, self.env["tailor.order.line"]).invoice_id
        self.pay(order)
        found = self.env(user=self.desk)["account.move"].search([])
        self.assertIn(invoice, found)
        self.assertNotIn(other, found)
        self.assertEqual(self.env(user=self.desk)["account.payment"].search([]).tailor_order_id, order)
        with self.assertRaises(AccessError):
            invoice.with_user(self.desk).button_draft()

    def test_fields_the_app_sets(self):
        order = self.order(self.shirt, user=self.desk, confirm=False, state="done")
        self.assertEqual(order.state, "draft")
        order.action_confirm()
        garment = order.garment_ids
        for vals in ({"state": "ready"}, {"billed": True}, {"net_unit": 1}, {"code": "X"}):
            with self.assertRaises(AccessError):
                garment.write(vals)
        with self.assertRaises(AccessError):
            garment.task_ids[0].state = "done"
        with self.assertRaises(UserError):
            self.order(self.suit, user=self.desk).garment_ids.trial_ids.state = "ok"

    def test_companies_are_separate(self):
        other = self.env["res.company"].create({"name": "Second Tailor"})
        branch = self.env["tailor.branch"]._get(other)
        self.assertEqual(branch.company_id, other)
        self.assertEqual(self.env["tailor.stage"].search_count([("company_id", "=", other.id), ("kind", "=", "ready")]), 1)
        client = self.env["tailor.client"].create({"name": "Elsewhere", "company_id": other.id})
        self.assertNotIn(client, self.env(user=self.boss)["tailor.client"].search([]))
        with self.assertRaises(UserError):
            self.order(self.shirt, client=client)
        with self.assertRaises(AccessError):
            client.with_user(self.desk).read(["name"])
