# -*- coding: utf-8 -*-
from odoo.tests import Form, tagged

from .common import TailorCommon


@tagged("post_install", "-at_install")
class TestScreens(TailorCommon):

    def test_all_views_load(self):
        """Every action in the app menu opens for the people who see it."""
        root = self.env.ref("scidecs_tailoring.menu_scidecs_tailoring_root")
        opened = 0
        for user in (self.worker, self.desk, self.boss):
            env = self.env(user=user)
            for menu in env["ir.ui.menu"].search([("id", "child_of", root.id), ("id", "in", list(env["ir.ui.menu"]._visible_menu_ids()))]):
                action = menu.sudo().action
                if not action or action._name != "ir.actions.act_window" or not action.res_model.startswith("tailor."):
                    continue
                with self.subTest(user=user.login, menu=menu.name):
                    model = env[action.res_model]
                    model.get_views([(False, mode) for mode in action.view_mode.split(",")] + [(False, "search")])
                    if not model._transient and model._auto:
                        model.search([], limit=5).read()
                    opened += 1
        self.assertGreater(opened, 30)

    def test_order_form(self):
        self.measure()
        with Form(self.env(user=self.desk)["tailor.order"]) as form:
            form.client_id = self.client
            with form.garment_ids.new() as garment:
                garment.type_id = self.shirt
                garment.quantity = 2
            with form.line_ids.new() as line:
                line.product_id = self.tie
            self.assertEqual(form.amount_total, 2360 + 590)
        order = form.record
        self.assertEqual(order.amount_total, 2950)
        self.assertEqual(order.garment_ids.person_id, self.client)
        self.assertTrue(order.garment_ids.set_id)

    def test_measure_form(self):
        with Form(self.env(user=self.desk)["tailor.measure.set"]) as form:
            form.client_id = self.client
            form.type_id = self.shirt
            self.assertEqual(len(form.line_ids), 2)
            with form.line_ids.edit(0) as line:
                line.value = 40.5
        self.assertEqual(form.record.line_ids[0].value, 40.5)

    def test_reports_render(self):
        self.measure()
        order = self.order({"type_id": self.shirt.id, "quantity": 2, "design_ids": [(0, 0, {"group_id": self.collar.id, "choice_id": self.special.id})]}, user=self.desk)
        garment = order.garment_ids
        self.make(garment, self.asha)
        order._deliver(garment, self.env["tailor.order.line"])
        jobs = self.order(self.shirt).garment_ids
        self.env["tailor.give"].create({"garment_ids": [(6, 0, jobs.ids)], "stage_id": self.stages["Embroidery"].id, "staff_id": self.zari.id, "company_id": self.company.id}).action_give()
        self.asha.plan_id = self.env["tailor.pay.plan"].create({"name": "P", "company_id": self.company.id})
        statement = self.env["tailor.pay.statement"].create({"staff_id": self.asha.id})
        statement.action_calculate()
        for user, name, record, text in (
                (self.desk, "slip_document", order, "not a tax invoice"), (self.worker, "card_document", garment, "Special"), (self.worker, "tag_document", garment, garment.code),
                (self.desk, "bill_document", order.delivery_ids, "Still to pay"), (self.desk, "jobwork_document", jobs.task_ids.jobwork_id, "Back by" if jobs.task_ids.jobwork_id.due_date else "Sent on"),
                (self.worker, "measures_document", garment.set_id, "Test Chest"), (self.boss, "statement_document", statement, "To pay")):
            with self.subTest(report=name):
                html = self.env["ir.actions.report"].with_user(user)._render_qweb_html("scidecs_tailoring." + name, record.ids)[0].decode()
                self.assertIn(text, html)
                if name in ("card_document", "tag_document"):
                    self.assertNotIn("1,180", html)
