# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import UserError

from ..models.tailor_branch import MANAGER, need

MONEY = "[('type', 'in', ('cash', 'bank', 'credit')), ('company_id', '=', company_id)]"
CLOSE = {"type": "ir.actions.act_window_close"}


class TailorJournalMixin(models.AbstractModel):
    _name = "tailor.journal.mixin"
    _description = "Choose How It Was Paid"

    @api.model
    def _first_journal(self, company):
        return self.env["account.journal"].search([("type", "in", ("cash", "bank", "credit")), ("company_id", "=", company.id)], order="type desc, sequence, id", limit=1)


class TailorPayment(models.TransientModel):
    """Take one or several payments on an order, or give back what was paid too much."""
    _name = "tailor.payment"
    _description = "Order Payment"
    _inherit = ["tailor.journal.mixin"]

    order_id = fields.Many2one("tailor.order", required=True, readonly=True)
    company_id = fields.Many2one(related="order_id.company_id")
    currency_id = fields.Many2one(related="order_id.currency_id")
    amount_total = fields.Monetary(related="order_id.amount_total", string="Order Total")
    amount_paid = fields.Monetary(related="order_id.amount_paid", string="Paid So Far")
    balance = fields.Monetary(related="order_id.balance")
    refund = fields.Boolean(compute="_compute_refund")
    line_ids = fields.One2many("tailor.payment.line", "wizard_id", string="Payments")
    left = fields.Monetary(string="Left After This", compute="_compute_left")

    @api.model
    def default_get(self, names):
        res = super().default_get(names)
        order = self.env["tailor.order"].browse(res.get("order_id"))
        if order and "line_ids" in names and not order.currency_id.is_zero(order.balance):
            # The first payment is usually the advance; after that, what is left.
            first = order.state in ("draft", "confirmed") and not order.amount_paid and order.kind != "counter"
            amount = min(order.advance_wanted or order.balance, order.balance) if first and order.balance > 0 else abs(order.balance)
            res["line_ids"] = [(0, 0, {"journal_id": self._first_journal(order.company_id).id, "amount": amount})]
        return res

    @api.depends("order_id")
    def _compute_refund(self):
        for rec in self:
            rec.refund = rec.order_id.balance < 0

    @api.depends("line_ids.amount", "order_id")
    def _compute_left(self):
        for rec in self:
            rec.left = abs(rec.order_id.balance) - sum(rec.line_ids.mapped("amount"))

    def action_pay(self):
        self.ensure_one()
        inbound = not self.refund
        lines = self.line_ids.filtered("amount")
        if not lines:
            raise UserError(self.env._("Enter an amount."))
        if self.order_id.state == "draft":
            self.order_id.action_confirm()
        for line in lines:
            self.order_id._register_payment(line.amount, line.journal_id, inbound=inbound, reference=line.reference or "")
        return CLOSE


class TailorPaymentLine(models.TransientModel):
    _name = "tailor.payment.line"
    _description = "Payment"

    wizard_id = fields.Many2one("tailor.payment", required=True, ondelete="cascade")
    company_id = fields.Many2one(related="wizard_id.company_id")
    currency_id = fields.Many2one(related="wizard_id.currency_id")
    journal_id = fields.Many2one("account.journal", string="Paid By", required=True, domain=MONEY)
    amount = fields.Monetary(required=True)
    reference = fields.Char(help="For example the card slip or transfer number.")


class TailorDeliver(models.TransientModel):
    """Hand over what is ready, with the bill and the payment in one step."""
    _name = "tailor.deliver"
    _description = "Deliver"
    _inherit = ["tailor.journal.mixin"]

    order_id = fields.Many2one("tailor.order", required=True, readonly=True)
    company_id = fields.Many2one(related="order_id.company_id")
    currency_id = fields.Many2one(related="order_id.currency_id")
    line_ids = fields.One2many("tailor.deliver.line", "wizard_id", string="Ready Garments")
    product_line_ids = fields.Many2many("tailor.order.line", string="Products and Charges", domain="[('order_id', '=', order_id), ('billed', '=', False), ('cancelled', '=', False), ('garment_id', '=', False)]")
    has_products = fields.Boolean(compute="_compute_has_products")
    waiting = fields.Integer(string="Pieces Not Ready Yet", compute="_compute_has_products")
    now_total = fields.Monetary(string="This Delivery", compute="_compute_to_pay")
    to_pay = fields.Monetary(string="To Pay Now", compute="_compute_to_pay", help="This delivery and earlier unpaid ones, less what was paid before.")
    journal_id = fields.Many2one("account.journal", string="Paid By", domain=MONEY, compute="_compute_journal_id", store=True, readonly=False, precompute=True)
    amount = fields.Monetary(string="Payment", compute="_compute_amount", store=True, readonly=False)
    reference = fields.Char()
    received_by = fields.Char(string="Handed To")
    print_bill = fields.Boolean(string="Print the Bill", default=True)

    @api.model
    def default_get(self, names):
        res = super().default_get(names)
        order = self.env["tailor.order"].browse(res.get("order_id"))
        if order:
            ready = order.garment_ids.filtered("done_quantity")
            res["line_ids"] = [(0, 0, {"garment_id": g.id, "quantity": g.done_quantity}) for g in ready]
            res["product_line_ids"] = [(6, 0, order.line_ids.filtered(lambda l: not l.billed and not l.cancelled and not l.garment_id).ids)]
        return res

    @api.depends("order_id")
    def _compute_has_products(self):
        for rec in self:
            order = rec.order_id
            rec.has_products = bool(order.line_ids.filtered(lambda l: not l.billed and not l.cancelled and not l.garment_id))
            rec.waiting = sum(g.quantity - g.done_quantity for g in order.garment_ids if g.state == "work")

    @api.depends("order_id")
    def _compute_journal_id(self):
        for rec in self:
            rec.journal_id = rec.journal_id or self._first_journal(rec.company_id or self.env.company)

    @api.depends("line_ids.quantity", "line_ids.garment_id", "product_line_ids")
    def _compute_to_pay(self):
        for rec in self:
            order = rec.order_id
            chosen = {l.garment_id: l.quantity for l in rec.line_ids if l.quantity > 0 and not l.garment_id.billed}
            garments = self.env["tailor.garment"].union(*chosen) if chosen else self.env["tailor.garment"]
            lines = rec.product_line_ids._origin | order.line_ids.filtered(lambda l: l.garment_id in rec.line_ids.filtered("quantity").garment_id and not l.billed and not l.cancelled)
            items = []
            for record, part, product, taxes, unit, qty, text in order._items(garments, lines) if garments or lines else []:
                share = min(chosen[record] / record.quantity, 1) if part != "line" else 1
                items.append((record, part, product, taxes, unit, qty * share, text))
            rec.now_total = order._totals(items)[2] if order else 0.0
            rec.to_pay = max(rec.now_total + sum(order._party_lines().mapped("amount_residual")), 0.0) if order else 0.0

    @api.depends("to_pay")
    def _compute_amount(self):
        for rec in self:
            rec.amount = rec.to_pay

    def action_deliver(self):
        self.ensure_one()
        order, garments = self.order_id, self.env["tailor.garment"]
        for line in self.line_ids.filtered(lambda l: l.quantity):
            garment = line.garment_id
            if line.quantity < 0 or line.quantity > garment.done_quantity:
                raise UserError(self.env._("%(count)s piece(s) of %(garment)s are ready.", count=garment.done_quantity, garment=garment.display_name))
            garments |= garment if line.quantity == garment.quantity else garment._split(line.quantity)
        if self.amount < 0:
            raise UserError(self.env._("Use Payment on the order to give money back."))
        delivery = order._deliver(garments, self.product_line_ids, self.received_by or "")
        if self.amount:
            if not self.journal_id:
                raise UserError(self.env._("Choose how it was paid."))
            order._register_payment(self.amount, self.journal_id, reference=self.reference or "")
        order._check_debt()
        if self.print_bill:
            return dict(delivery.action_print(), close_on_report_download=True)
        return CLOSE


class TailorDeliverLine(models.TransientModel):
    _name = "tailor.deliver.line"
    _description = "Garment to Hand Over"

    wizard_id = fields.Many2one("tailor.deliver", required=True, ondelete="cascade")
    garment_id = fields.Many2one("tailor.garment", required=True)
    code = fields.Char(related="garment_id.code")
    ready = fields.Integer(related="garment_id.done_quantity", string="Ready")
    ordered = fields.Integer(related="garment_id.quantity", string="Of")
    quantity = fields.Integer(string="Hand Over", help="0 leaves it here.")


class TailorCancel(models.TransientModel):
    _name = "tailor.cancel"
    _description = "Cancel Garments"

    order_id = fields.Many2one("tailor.order", required=True, readonly=True)
    currency_id = fields.Many2one(related="order_id.currency_id")
    garment_ids = fields.Many2many("tailor.garment", string="Garments", domain="[('order_id', '=', order_id), ('billed', '=', False), ('state', 'in', ('draft', 'work', 'ready'))]")
    line_ids = fields.Many2many("tailor.order.line", string="Products and Charges", domain="[('order_id', '=', order_id), ('billed', '=', False), ('cancelled', '=', False)]")
    charge = fields.Monetary(string="Charge Kept", help="Before tax. Billed at once; what was paid more can be given back with Payment.")
    paid = fields.Monetary(related="order_id.amount_paid", string="Paid So Far")
    reason = fields.Char()

    @api.model
    def default_get(self, names):
        res = super().default_get(names)
        order = self.env["tailor.order"].browse(res.get("order_id"))
        if order and not res.get("garment_ids"):
            res["garment_ids"] = [(6, 0, order.garment_ids.filtered(lambda g: not g.billed and g.state in ("draft", "work", "ready")).ids)]
            res["line_ids"] = [(6, 0, order.line_ids.filtered(lambda l: not l.billed and not l.cancelled).ids)]
        return res

    def action_cancel(self):
        self.ensure_one()
        order = self.order_id
        order._cancel(self.garment_ids, self.line_ids, self.charge, self.reason or "")
        if order.currency_id.compare_amounts(order.balance, 0) < 0:
            return order.action_pay()  # the customer gets money back
        return CLOSE


class TailorRefund(models.TransientModel):
    _name = "tailor.refund"
    _description = "Take Back and Refund"
    _inherit = ["tailor.journal.mixin"]

    garment_id = fields.Many2one("tailor.garment", required=True, readonly=True)
    order_id = fields.Many2one(related="garment_id.order_id")
    company_id = fields.Many2one(related="garment_id.company_id")
    percent = fields.Float(string="Refund (%)", default=100.0, required=True, help="Less than 100 when the customer keeps the garment and gets some money back.")
    reason = fields.Char(required=True)
    journal_id = fields.Many2one("account.journal", string="Money Back From", domain=MONEY, help="Empty: the amount stays with the customer's order, and Payment gives it back later.")

    def action_refund(self):
        self.ensure_one()
        self.order_id._refund(self.garment_id, self.percent, self.reason, self.journal_id)
        return CLOSE


class TailorStaffPayment(models.TransientModel):
    """Pay a statement, or give an advance."""
    _name = "tailor.staff.payment"
    _description = "Pay Staff"
    _inherit = ["tailor.journal.mixin"]

    statement_id = fields.Many2one("tailor.pay.statement")
    staff_id = fields.Many2one("tailor.staff", string="Person")
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    to_pay = fields.Monetary(related="statement_id.to_pay")
    amount = fields.Monetary()
    note = fields.Char()
    journal_id = fields.Many2one("account.journal", string="Paid From", required=True, domain=MONEY, default=lambda self: self._first_journal(self.env.company))

    def action_pay(self):
        self.ensure_one()
        need(self.env, MANAGER, self.env._("Only a manager can pay staff."))
        if self.statement_id:
            self.statement_id._pay(self.journal_id)
            return CLOSE
        if not self.staff_id:
            raise UserError(self.env._("Choose who gets the advance."))
        branch = self.staff_id.branch_id
        payment = branch._pay(self.staff_id._pay_partner(), self.amount, self.journal_id, self.env._("Advance, %s", self.staff_id.name), inbound=False, supplier=True)
        self.env["tailor.advance"].sudo().create({"staff_id": self.staff_id.id, "date": branch._today(), "amount": self.amount, "note": self.note, "payment_id": payment.id})
        return {"type": "ir.actions.act_window", "name": self.env._("Advances"), "res_model": "tailor.advance", "views": [[False, "list"]]}
