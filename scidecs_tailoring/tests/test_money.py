# -*- coding: utf-8 -*-
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common import TailorCommon


@tagged("post_install", "-at_install")
class TestMoney(TailorCommon):

    def ready(self, *garments, **vals):
        order = self.order(*garments, **vals)
        for garment in order.garment_ids:
            self.make(garment)
        return order

    def no_lines(self):
        return self.env["tailor.order.line"]

    def test_advance_and_balance(self):
        """T30: the advance is matched with the invoice, the rest is paid at delivery."""
        order = self.ready(self.shirt, user=self.desk)
        dialog = self.env(user=self.desk)["tailor.payment"].with_context(default_order_id=order.id).create({})
        self.assertEqual((dialog.line_ids.amount, dialog.left), (590, 590))
        dialog.action_pay()
        self.assertEqual((order.amount_paid, order.balance), (590, 590))
        deliver = self.env(user=self.desk)["tailor.deliver"].with_context(default_order_id=order.id).create({"received_by": "Driver", "print_bill": True})
        self.assertEqual((deliver.now_total, deliver.to_pay, deliver.amount), (1180, 590, 590))
        self.assertEqual(deliver.action_deliver()["type"], "ir.actions.report")
        invoice = order.delivery_ids.invoice_id
        self.assertEqual((order.state, order.balance, invoice.amount_total, invoice.amount_residual, order.delivery_ids.received_by), ("done", 0, 1180, 0, "Driver"))
        with self.assertRaises(UserError):
            self.pay(order, 10)

    def test_part_delivery(self):
        """T31: two of three are ready; the advance is used first."""
        order = self.order(self.shirt, self.shirt, self.suit)
        self.pay(order, 3000)
        shirts = order.garment_ids.filtered(lambda g: g.type_id == self.shirt)
        for garment in shirts:
            self.make(garment)
        first = order._deliver(shirts, self.no_lines())
        self.assertEqual((first.amount_total, first.invoice_id.amount_residual, order.state, order.amount_open), (2360, 0, "part", 5900))
        self.assertEqual((order.balance, order.due), (2360 + 5900 - 3000, 0))
        self.make(order.garment_ids - shirts)
        second = order._deliver(order.garment_ids - shirts, self.no_lines())
        self.assertEqual((second.invoice_id.amount_residual, order.due), (5260, 5260))
        self.pay(order)
        self.assertEqual((order.state, order.balance, second.invoice_id.amount_residual), ("done", 0, 0))

    def test_not_ready(self):
        order = self.order(self.shirt)
        with self.assertRaises(UserError):
            order._deliver(order.garment_ids, self.no_lines())

    def test_discount_limit(self):
        """T32: up to the limit at the counter, more by a manager; discounts add up."""
        self.branch.discount_limit = 10
        order = self.order(self.shirt, discount=10, user=self.desk)
        self.assertEqual(order.amount_total, 900 * 1.18)
        with self.assertRaises(AccessError):
            order.discount = 15
        with self.assertRaises(AccessError):
            order.garment_ids.discount = 5
        with self.assertRaises(AccessError):
            order.garment_ids.base_price = 500
        order.garment_ids.with_user(self.boss).discount = 5
        self.assertEqual(order.garment_ids.net_unit, 855)
        with self.assertRaises(AccessError):
            self.order(kind="counter", user=self.desk, lines=[{"product_id": self.tie.id, "price_unit": 1}])
        with self.assertRaises(AccessError):
            self.order({"type_id": self.shirt.id, "fabric_from": "stock", "fabric_id": self.fabric.id, "fabric_price": 1}, user=self.desk)

    def test_same_total_as_invoice(self):
        """T33: mixed taxes, odd prices, metres and discounts: bill and invoice agree."""
        included = self.tax5.copy({"name": "Incl", "price_include_override": "tax_included"} if "price_include_override" in self.tax5._fields else {"name": "Incl", "price_include": True})
        self.suit.tax_ids = included
        self.shirt.price = 333.33
        order = self.ready({"type_id": self.shirt.id, "quantity": 3, "fabric_from": "stock", "fabric_id": self.fabric.id, "fabric_planned": 6.35}, self.suit, self.shirt,
                           discount=7.5, urgent=True, urgent_percent=12.5, lines=[{"product_id": self.tie.id, "quantity": 3, "discount": 3}])
        total = order.amount_total
        self.assertAlmostEqual(total, sum(order.garment_ids.mapped("price_total")) + sum(order.line_ids.mapped("price_total")), delta=0.05)
        delivery = order._deliver(order.garment_ids, order.line_ids)
        invoice = delivery.invoice_id
        self.assertEqual((invoice.amount_total, invoice.amount_untaxed, invoice.state), (total, delivery.amount_untaxed, "posted"))
        self.assertEqual(order.amount_total, total)

    def test_cancel_after_cutting(self):
        """T34: keep a charge, give the rest back."""
        self.branch.charge_tax_ids = self.tax18
        order = self.order(self.shirt, self.suit, user=self.desk)
        self.pay(order, 4000)
        self.work(order.garment_ids[0], "Cutting")
        dialog = self.env(user=self.desk)["tailor.cancel"].with_context(default_order_id=order.id).create({"charge": 500, "reason": "Changed plans"})
        action = dialog.action_cancel()
        self.assertEqual(action["res_model"], "tailor.payment")
        self.assertEqual((set(order.garment_ids.mapped("state")), order.amount_total, order.balance), ({"cancelled"}, 590, 590 - 4000))
        with self.assertRaises(UserError):
            order._register_payment(5000, self.cash, inbound=False)
        back = self.env(user=self.desk)["tailor.payment"].with_context(**action["context"]).create({})
        self.assertTrue(back.refund)
        back.action_pay()
        self.assertEqual((order.balance, order.amount_paid, order.state), (0, 590, "done"))

    def test_cancel_one_or_all(self):
        order = self.order(self.shirt, self.suit)
        order._cancel(order.garment_ids[0], self.no_lines())
        self.assertEqual((order.state, order.amount_total, order.garment_ids.task_ids.garment_id), ("confirmed", 5900, order.garment_ids[1]))
        order._cancel(order.garment_ids[1], self.no_lines())
        self.assertEqual((order.state, order.amount_total, order.balance), ("cancelled", 0, 0))
        order.action_draft()
        self.assertEqual((order.state, order.amount_total), ("draft", 7080))
        with self.assertRaises(UserError):
            order._cancel(order.garment_ids[0], self.no_lines())
        order._cancel(order.garment_ids, self.no_lines())
        self.assertEqual(order.state, "cancelled")

    def test_refund(self):
        """T35: a manager takes a garment back: credit note and money."""
        order = self.ready({"type_id": self.shirt.id, "fabric_from": "stock", "fabric_id": self.fabric.id}, self.shirt)
        order._deliver(order.garment_ids, self.no_lines())
        self.pay(order)
        garment = order.garment_ids.filtered("fabric_id")
        vals = {"garment_id": garment.id, "reason": "Wrong colour", "journal_id": self.cash.id}
        with self.assertRaises(AccessError):
            order.with_user(self.desk)._refund(garment, 100, "No")
        self.env(user=self.boss)["tailor.refund"].create(dict(vals, percent=25)).action_refund()
        self.assertEqual((garment.state, garment.refunded_percent, order.balance), ("delivered", 25, 0))
        with self.assertRaises(UserError):
            self.env(user=self.boss)["tailor.refund"].create(vals).action_refund()  # more than is left
        self.env(user=self.boss)["tailor.refund"].create(dict(vals, percent=75)).action_refund()
        self.assertEqual((garment.state, order.amount_total, order.amount_paid, order.balance), ("refunded", 1180, 1180, 0))
        credits = order.delivery_ids.filtered(lambda d: d.kind == "back").invoice_id
        self.assertEqual((set(credits.mapped("move_type")), sum(credits.mapped("amount_total")), sum(credits.mapped("amount_residual"))), ({"out_refund"}, 1600, 0))

    def test_pay_later(self):
        """T36: up to the limit of the customer; above it a manager."""
        order = self.ready(self.shirt, user=self.desk)
        def dialog(user):
            return self.env(user=user)["tailor.deliver"].with_context(default_order_id=order.id).create({"amount": 0, "print_bill": False})
        with self.assertRaises(UserError):
            self.client.with_user(self.desk).pay_later_limit = 5000
        with self.assertRaises(UserError), self.cr.savepoint():
            dialog(self.desk).action_deliver()
        self.env.invalidate_all()
        self.client.with_user(self.boss).pay_later_limit = 2000
        dialog(self.desk).action_deliver()
        self.assertEqual((order.due, self.client.owes), (1180, 1180))

    def test_paid_in_accounting(self):
        """An accountant registers the payment on the invoice: the order shows it as paid."""
        order = self.ready(self.shirt)
        invoice = order._deliver(order.garment_ids, self.no_lines()).invoice_id
        self.env["account.payment.register"].with_context(active_model="account.move", active_ids=invoice.ids).create({"journal_id": self.cash.id})._create_payments()
        self.assertEqual((order.balance, order.due), (0, 0))

    def test_undo(self):
        order = self.ready(self.shirt, lines=[{"product_id": self.tie.id}])
        delivery = order._deliver(order.garment_ids, order.line_ids)
        with self.assertRaises(UserError):
            delivery.action_undo()
        delivery.invoice_id.button_draft()
        delivery.invoice_id.button_cancel()
        with self.assertRaises(AccessError):
            delivery.with_user(self.desk).action_undo()
        delivery.action_undo()
        self.assertEqual((order.state, order.garment_ids.state, order.line_ids.billed, order.amount_total), ("confirmed", "ready", False, 1770))
        self.assertEqual(self.tie.with_context(location=self.branch._stock_location().id).qty_available, 10)
        order._deliver(order.garment_ids, order.line_ids)
        self.assertEqual((order.state, order.amount_billed), ("done", 1770))

    def test_twice(self):
        order = self.ready(self.shirt)
        order._deliver(order.garment_ids, self.no_lines())
        with self.assertRaises(UserError):
            order._deliver(order.garment_ids, self.no_lines())
        with self.assertRaises(UserError):
            order.garment_ids.with_user(self.boss).base_price = 5
        with self.assertRaises(UserError):
            order.delivery_ids.unlink()

    def test_free_garment(self):
        order = self.ready({"type_id": self.shirt.id, "base_price": 0})
        delivery = order._deliver(order.garment_ids, self.no_lines())
        self.assertEqual((delivery.amount_total, order.state), (0, "done"))
