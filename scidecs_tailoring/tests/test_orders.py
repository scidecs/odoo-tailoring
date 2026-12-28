# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import TailorCommon


@tagged("post_install", "-at_install")
class TestOrders(TailorCommon):

    def stock(self, product):
        return product.with_context(location=self.branch._stock_location().id).qty_available

    def test_many_garments(self):
        """T7, T8: a line per garment with design extras, each with its own tag."""
        order = self.order({"type_id": self.shirt.id, "design_ids": [(0, 0, {"group_id": self.collar.id, "choice_id": self.special.id})]}, self.shirt, self.suit)
        shirts = order.garment_ids.filtered(lambda g: g.type_id == self.shirt)
        self.assertEqual(sorted(shirts.mapped("net_unit")), [1000, 1100])
        self.assertEqual(order.amount_total, round((1100 + 1000 + 5000) * 1.18, 2))
        self.assertEqual(sorted(order.garment_ids.mapped("code")), ["%s-%s" % (order.name, i) for i in (1, 2, 3)])
        self.assertIn("Collar: Special", shirts.filtered("design_extra").design_text)
        # Every design question has a line, answered or not.
        self.assertEqual(shirts.design_ids.group_id, self.collar)
        with self.assertRaises(ValidationError):
            self.env["tailor.garment.design"].create({"garment_id": shirts[0].id, "group_id": self.collar.id, "choice_id": self.env["tailor.choice.group"].create(
                {"name": "Cuff", "type_id": self.shirt.id, "choice_ids": [(0, 0, {"name": "Round"})]}).choice_ids.id})

    def test_own_fabric(self):
        """T10: measured in the shop, shared by two garments, the rest given back."""
        cloth = self.env["tailor.cloth"].create({"client_id": self.client.id, "description": "Navy", "said": 6, "metres": 5.8})
        own = {"fabric_from": "own", "cloth_id": cloth.id}
        order = self.order(dict(own, type_id=self.suit.id), dict(own, type_id=self.shirt.id), user=self.desk)
        self.assertEqual((cloth.planned, round(cloth.left, 2)), (5, 0.8))
        self.assertEqual(order.amount_total, 6000 * 1.18)
        suit = order.garment_ids.filtered(lambda g: g.type_id == self.suit)
        cut = suit.task_ids.filtered(lambda t: t.stage_id.takes_fabric)
        action = cut.with_user(self.desk).action_done()
        self.assertEqual(action["res_model"], "tailor.cut")
        self.env(user=self.desk)["tailor.cut"].with_context(**action["context"]).create({"used": 3.3}).action_done()
        self.assertEqual((round(suit.fabric_used, 2), round(suit.fabric_diff, 2), round(cloth.left, 2)), (3.3, 0.3, 0.5))
        cloth.with_user(self.desk).action_return()
        self.assertEqual((round(cloth.returned, 2), round(cloth.left, 2)), (0.5, 0))
        with self.assertRaises(UserError):
            cloth.action_return()
        with self.assertRaises(ValidationError):
            cloth.metres = 1
        with self.assertRaises(ValidationError):
            self.order(dict(own, type_id=self.shirt.id), client=self.school)
        with self.assertRaises(ValidationError):
            self.order({"type_id": self.shirt.id, "fabric_from": "own"})

    def test_own_fabric_too_short(self):
        cloth = self.env["tailor.cloth"].create({"client_id": self.client.id, "description": "Short", "metres": 1})
        order = self.order({"type_id": self.shirt.id, "fabric_from": "own", "cloth_id": cloth.id}, confirm=False)
        self.assertTrue(order.garment_ids.fabric_short)
        self.assertIn("Not enough fabric", order.warning)

    def test_shelf_fabric_and_trims(self):
        """T11, T12: planned metres on the bill, used metres and trims out of stock."""
        order = self.order({"type_id": self.shirt.id, "fabric_from": "stock", "fabric_id": self.fabric.id, "quantity": 2})
        garment = order.garment_ids
        self.assertEqual(garment.fabric_planned, 4)
        self.assertEqual(order.amount_total, 2360 + 4 * 200 * 1.05)
        self.assertEqual(self.stock(self.fabric), 50)
        garment.fabric_used = 4.5
        self.work(garment, "Cutting")
        self.assertEqual(self.stock(self.fabric), 45.5)
        garment.with_user(self.desk).fabric_used = 4.2  # corrected afterwards
        self.assertAlmostEqual(self.stock(self.fabric), 45.8, 2)
        self.assertEqual(self.stock(self.button), 500)
        self.make(garment)
        self.assertEqual(self.stock(self.button), 482)
        self.assertEqual(order.amount_total, 2360 + 840)
        with self.assertRaises(UserError):
            garment.trim_ids.with_user(self.desk).quantity = 1

    def test_urgent_and_dates(self):
        """T13, T14: extra percentage, first on the board, how much is promised that day."""
        first = self.order({"type_id": self.shirt.id, "quantity": 3})
        order = self.order(self.shirt, urgent=True, urgent_percent=25)
        self.assertEqual(order.amount_total, 1250 * 1.18)
        self.assertEqual((order.load, first.load), (3, 1))
        self.assertEqual(self.env["tailor.garment"].search([("order_id", "in", (first | order).ids)])[0], order.garment_ids)
        auto = self.env["tailor.order"].create({"client_id": self.client.id})
        self.assertEqual(auto.promised_date, auto.date + timedelta(days=self.branch.delivery_days))
        self.assertEqual(auto.trial_date, auto.promised_date - timedelta(days=self.branch.trial_days))
        with self.assertRaises(ValidationError):
            auto.promised_date = auto.date - timedelta(days=1)

    def test_only_trial_date_given(self):
        day = self.today + timedelta(days=2)
        order = self.order(self.suit, trial_date=day)
        self.assertEqual((order.trial_date, order.garment_ids.trial_date, order.promised_date), (day, day, self.soon))

    def test_bulk_sizes_in_lots(self):
        """T43, T45: 120 shirts by size, 60 of them delivered first."""
        self.env["tailor.measure.set"].create({"is_size": True, "size": "M", "type_id": self.shirt.id})
        order = self.order(client=self.school, confirm=False, kind="bulk", user=self.desk)
        wizard = self.env(user=self.desk)["tailor.bulk"].create({"order_id": order.id, "type_ids": [(6, 0, self.shirt.ids)], "how": "size", "fabric_from": "stock", "fabric_id": self.fabric.id,
                                                                 "size_line_ids": [(0, 0, {"size": "m", "quantity": 8}), (0, 0, {"size": "XXL", "quantity": 4})]})
        wizard.action_add()
        medium, large = order.garment_ids.sorted("sequence")
        self.assertEqual((medium.quantity, medium.set_id.size, medium.set_missing), (8, "M", False))
        self.assertEqual((large.set_missing, large.note), (True, "Size XXL"))
        order.action_confirm()
        total = order.amount_total
        self.assertEqual(total, 12 * 1180 + 12 * 420)
        # Five of the eight are finished: only they can go.
        self.work(medium, "Cutting")
        for stage in ("Stitching", "Finishing"):
            medium.task_ids.filtered(lambda t: t.stage_id.name == stage)._split(5).action_done()
        self.assertEqual((medium.done_quantity, medium.state), (5, "work"))
        dialog = self.env(user=self.boss)["tailor.deliver"].with_context(default_order_id=order.id).create({"amount": 0, "print_bill": False})
        self.assertEqual(dialog.line_ids.quantity, 5)
        self.assertEqual(dialog.now_total, 5 * 1600)
        dialog.line_ids.quantity = 6
        with self.assertRaises(UserError):
            dialog.action_deliver()
        dialog.line_ids.quantity = 5
        dialog.action_deliver()
        self.assertEqual((order.state, order.amount_billed, order.amount_total), ("part", 8000, total))
        self.assertEqual(medium.quantity, 3)
        self.assertEqual(sum(order.garment_ids.mapped("quantity")), 12)
        self.assertEqual(sum(order.garment_ids.mapped("fabric_planned")), 24)
        for garment in order.garment_ids.filtered(lambda g: g.state == "work"):
            self.make(garment)
        order._deliver(order.garment_ids.filtered(lambda g: g.state == "ready"), self.env["tailor.order.line"])
        self.assertEqual((order.state, len(order.delivery_ids), order.amount_billed, order.balance), ("done", 2, total, total - order.amount_paid))

    def test_bulk_people(self):
        """T44: people pasted from a list, a garment for each."""
        order = self.order(client=self.school, confirm=False, kind="bulk")
        wizard = self.env["tailor.bulk"].create({"order_id": order.id, "type_ids": [(6, 0, (self.shirt | self.suit).ids)], "how": "people", "names": "Anna, 12, Sales\nBen\t13\tSales\n\nCleo"})
        wizard.action_add()
        self.assertEqual(len(order.garment_ids), 6)
        people = order.garment_ids.person_id
        self.assertEqual((people.parent_id, set(people.mapped("code"))), (self.school, {"12", "13", False}))
        wizard.copy().action_add()  # known people are used again
        self.assertEqual(self.env["tailor.client"].search_count([("parent_id", "=", self.school.id)]), 3)
        with self.assertRaises(UserError):
            self.env["tailor.bulk"].create({"order_id": order.id, "type_ids": [(6, 0, self.shirt.ids)], "how": "people"}).action_add()

    def test_counter_sale(self):
        """T37: sold from the shelf, billed and paid at once."""
        order = self.order(kind="counter", confirm=False, user=self.desk, lines=[{"product_id": self.tie.id, "quantity": 2}, {"product_id": self.fabric.id, "quantity": 3}])
        self.assertEqual(order.amount_total, 1180 + 630)
        order.action_deliver()
        dialog = self.env(user=self.desk)["tailor.deliver"].with_context(default_order_id=order.id).create({"print_bill": False})
        self.assertEqual((len(dialog.product_line_ids), dialog.to_pay, dialog.amount), (2, 1810, 1810))
        dialog.action_deliver()
        self.assertEqual((order.state, order.balance, order.delivery_ids.invoice_id.sudo().amount_residual), ("done", 0, 0))
        self.assertEqual((self.stock(self.tie), self.stock(self.fabric)), (8, 47))

    def test_change_while_in_work(self):
        order = self.order({"type_id": self.shirt.id, "quantity": 2}, user=self.desk)
        garment = order.garment_ids
        garment.quantity = 3
        self.assertEqual((set(garment.task_ids.mapped("quantity")), garment.trim_ids.quantity), ({3}, 27))
        garment.type_id = self.suit
        self.assertEqual((garment.state, garment.trial_ids.state, len(garment.task_ids), order.amount_total), ("work", "planned", 3, 3 * 5900))
        self.work(garment, "Cutting")
        with self.assertRaises(UserError):
            garment.quantity = 1
        # A garment added later gets its tag and steps at once.
        order.write({"garment_ids": [(0, 0, {"type_id": self.shirt.id})]})
        self.assertEqual(order.garment_ids.filtered(lambda g: g.type_id == self.shirt).state, "work")
        with self.assertRaises(UserError):
            order.client_id = self.school
        with self.assertRaises(UserError):
            order.unlink()

    def test_back_to_new_and_copy(self):
        order = self.order(self.shirt, self.suit)
        order.action_draft()
        self.assertEqual((order.state, set(order.garment_ids.mapped("state")), len(order.garment_ids.task_ids)), ("draft", {"draft"}, 0))
        codes = set(order.garment_ids.mapped("code"))
        order.action_confirm()
        self.assertEqual(set(order.garment_ids.mapped("code")), codes)
        again = order.copy()
        self.assertEqual((again.state, len(again.garment_ids), again.garment_ids.mapped("code"), again.amount_total), ("draft", 2, [False, False], order.amount_total))
        self.work(order.garment_ids[0], "Cutting")
        with self.assertRaises(UserError):
            order.action_draft()

    def test_bad_input(self):
        with self.assertRaises(UserError):
            self.order()
        with self.assertRaises(ValidationError):
            self.order({"type_id": self.shirt.id, "base_price": -5})
        with self.assertRaises(ValidationError):
            self.order(self.shirt, discount=120)
        with self.assertRaises(AccessError):
            self.order(self.shirt, user=self.desk).state = "done"
        with self.assertRaises(UserError):
            self.order(self.shirt)._deliver(self.env["tailor.garment"], self.env["tailor.order.line"])

    def test_messages(self):
        """Texts are filled in and only opened."""
        order = self.order(self.shirt, self.suit)
        self.make(order.garment_ids.filtered(lambda g: g.type_id == self.shirt))
        url = order.action_whatsapp_ready()["url"]
        self.assertIn("wa.me/919000012345", url)
        self.assertNotIn("%7B", url)
        suit = order.garment_ids.filtered(lambda g: g.type_id == self.suit)
        self.assertNotIn("%7B", suit.trial_ids.action_whatsapp()["url"])
        self.assertTrue(suit.action_whatsapp()["url"])
