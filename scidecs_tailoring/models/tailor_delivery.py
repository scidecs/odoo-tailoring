# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import float_compare

from . import compat
from .tailor_branch import MANAGER, need


class TailorDelivery(models.Model):
    """What was handed over at one time, with one Odoo invoice of exactly the same total. Or what was taken back, with a credit note."""
    _name = "tailor.delivery"
    _description = "Delivery"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date desc, id desc"
    _check_company_auto = True

    name = fields.Char(string="Delivery No.", readonly=True, copy=False, default="New")
    kind = fields.Selection([("out", "Delivery"), ("back", "Taken Back")], string="Type", required=True, readonly=True, default="out")
    order_id = fields.Many2one("tailor.order", required=True, readonly=True, ondelete="restrict", index=True, check_company=True)
    client_id = fields.Many2one(related="order_id.client_id", store=True, index=True)
    branch_id = fields.Many2one(related="order_id.branch_id", store=True)
    company_id = fields.Many2one(related="order_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    date = fields.Date(required=True, readonly=True, index=True)
    line_ids = fields.One2many("tailor.delivery.line", "delivery_id", string="Lines", readonly=True)
    piece_count = fields.Integer(string="Pieces", compute="_compute_piece_count", store=True)
    amount_untaxed = fields.Monetary(string="Before Tax", readonly=True)
    amount_tax = fields.Monetary(string="Tax", readonly=True)
    amount_total = fields.Monetary(string="Total", readonly=True, help="Below zero when something was taken back.")
    invoice_id = fields.Many2one("account.move", string="Invoice", readonly=True, copy=False, index=True)
    invoice_state = fields.Selection(related="invoice_id.payment_state", string="Payment", compute_sudo=True)
    received_by = fields.Char(string="Handed To", readonly=True)
    note = fields.Char()

    @api.depends("line_ids.quantity", "line_ids.part")
    def _compute_piece_count(self):
        for rec in self:
            rec.piece_count = sum(rec.line_ids.filtered(lambda l: l.part in ("make", "again")).mapped("quantity"))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals["name"] = self.env["ir.sequence"].next_by_code("tailor.delivery") or "New"
        return super().create(vals_list)

    @api.ondelete(at_uninstall=False)
    def _unlink_never(self):
        if any(rec.invoice_id or rec.line_ids for rec in self):
            raise UserError(self.env._("A delivery can't be deleted. A manager can undo it after its invoice was cancelled."))

    def action_view_invoice(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "name": self.env._("Invoice"), "res_model": "account.move", "view_mode": "form", "res_id": self.invoice_id.id}

    def action_print(self):
        return self.env.ref("scidecs_tailoring.report_bill").report_action(self)

    def _invoice_vals(self):
        self.ensure_one()
        order, back = self.order_id, self.kind == "back"
        partner = order.client_id._contact()
        term = partner.with_company(self.company_id).property_payment_term_id if order.client_id.kind == "company" and not back else False
        vals = {
            "move_type": "out_refund" if back else "out_invoice", "partner_id": partner.id, "company_id": self.company_id.id, "currency_id": self.currency_id.id,
            "invoice_origin": "%s, %s" % (order.name, self.name), "tailor_order_id": order.id, "invoice_date": self.date,
            # The taxes on the order are the ones on the invoice.
            "fiscal_position_id": False, "invoice_payment_term_id": term.id if term and not term.early_discount else False,
            "invoice_line_ids": [(0, 0, {
                "sequence": i, "product_id": line.product_id.id, "name": line.name, "quantity": line.quantity, "price_unit": line.price_unit, "discount": 0.0,
                "tax_ids": [(6, 0, line.tax_ids.ids)]}) for i, line in enumerate(self.line_ids.filtered(lambda l: l.part != "again"), 1)]}
        Move = self.env["account.move"]
        if "invoice_cash_rounding_id" in Move._fields:
            vals["invoice_cash_rounding_id"] = False
        if order.tax_mode:
            vals["document_tax_mode"] = order.tax_mode
        if "l10n_in_state_id" in Move._fields and self.company_id.country_id.code == "IN" and self.company_id.state_id:
            vals["l10n_in_state_id"] = self.company_id.state_id.id  # handed over at the shop
        return vals

    def _book(self, items):
        """Write the lines, make and post the invoice, and stop if it is not exactly the same."""
        self.ensure_one()
        order, currency = self.order_id, self.currency_id
        self.env["tailor.delivery.line"].create([{
            "delivery_id": self.id, "sequence": i, "part": part, "garment_id": rec.id if rec._name == "tailor.garment" else rec.garment_id.id,
            "line_id": rec.id if rec._name == "tailor.order.line" else False, "product_id": product.id, "name": text, "quantity": qty, "price_unit": unit,
            "tax_ids": [(6, 0, taxes.ids)]} for i, (rec, part, product, taxes, unit, qty, text) in enumerate(items, 1)])
        billed = [item for item in items if item[1] != "again"]
        untaxed, tax, total = order._totals(billed)
        if any(unit for _r, _p, _pr, _t, unit, _q, _x in billed):
            move = self.env["account.move"].sudo().with_company(self.company_id).create(self._invoice_vals())
            for ours, theirs in ((untaxed, move.amount_untaxed), (total, move.amount_total)):
                if currency.compare_amounts(ours, theirs):
                    raise UserError(self.env._("The invoice comes to %(invoice)s but the bill to %(bill)s, so nothing was saved. Check the taxes.",
                                               invoice=self.branch_id._money(theirs), bill=self.branch_id._money(ours)))
            move.action_post()
            self.invoice_id = move
        sign = -1 if self.kind == "back" else 1
        self.write({"amount_untaxed": sign * untaxed, "amount_tax": sign * tax, "amount_total": sign * total})

    def action_undo(self):
        """Put a delivery back after its invoice was cancelled or credited in accounting."""
        need(self.env, MANAGER, self.env._("Only a manager can undo a delivery."))
        for rec in self.sudo():
            invoice, order = rec.invoice_id, rec.order_id
            if rec.kind == "back":
                raise UserError(self.env._("A refund can't be undone. Take a new order instead."))
            if invoice and invoice.state != "cancel" and invoice.payment_state != "reversed":
                raise UserError(self.env._("Cancel invoice %s or credit it in full first.", invoice.name))
            garments = rec.line_ids.filtered(lambda l: l.part in ("make", "again")).garment_id
            if garments.filtered(lambda g: g.state != "delivered" or g.refunded_percent):
                raise UserError(self.env._("A garment of %s came back or was refunded since.", rec.name))
            first = rec.line_ids.filtered(lambda l: l.part == "make").garment_id
            order.branch_id._stock_out([(l.product_id, l.quantity) for l in rec.line_ids if l.part == "line"], self.env._("%s, back", rec.name), usage="customer", back=True)
            rec.line_ids.line_id.write({"billed": False})
            first.write({"billed": False})
            garments.write({"state": "ready", "delivered_date": False, "stage_id": self.env["tailor.stage"]._special("ready", rec.company_id).id})
            self.env["tailor.earning"].sudo().search([("delivery_id", "=", rec.id)])._take_back()
            order.message_post(body=self.env._("%s undone. The garments are ready again.", rec.name))
            rec.line_ids.unlink()
            rec.write({"invoice_id": False, "amount_untaxed": 0, "amount_tax": 0, "amount_total": 0, "note": self.env._("Undone")})
            order._refresh_state()


class TailorDeliveryLine(models.Model):
    _name = "tailor.delivery.line"
    _description = "Delivered Item"
    _order = "delivery_id, sequence, id"

    delivery_id = fields.Many2one("tailor.delivery", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="delivery_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    client_id = fields.Many2one(related="delivery_id.client_id", store=True)
    branch_id = fields.Many2one(related="delivery_id.branch_id", store=True)
    order_id = fields.Many2one(related="delivery_id.order_id", store=True)
    date = fields.Date(related="delivery_id.date", store=True)
    kind = fields.Selection(related="delivery_id.kind", store=True)
    sequence = fields.Integer(default=10)
    part = fields.Selection([("make", "Garment"), ("fabric", "Fabric"), ("line", "Product or Charge"), ("again", "Handed Over Again")], string="What", required=True)
    garment_id = fields.Many2one("tailor.garment", index=True, ondelete="restrict")
    type_id = fields.Many2one(related="garment_id.type_id", string="Garment Type", store=True)
    line_id = fields.Many2one("tailor.order.line", index=True, ondelete="restrict")
    product_id = fields.Many2one("product.product", ondelete="restrict")
    name = fields.Text(string="Description", required=True)
    quantity = fields.Float(string="Qty", digits=compat.QTY_DIGITS)
    price_unit = fields.Float(string="Price", digits=(16, 6))
    tax_ids = fields.Many2many("account.tax", string="Taxes")
    price_subtotal = fields.Monetary(string="Before Tax", compute="_compute_amounts", store=True)
    price_total = fields.Monetary(string="Amount", compute="_compute_amounts", store=True)

    @api.depends("quantity", "price_unit", "tax_ids", "delivery_id.kind")
    def _compute_amounts(self):
        for line in self:
            sign = -1 if line.delivery_id.kind == "back" else 1
            res = compat.compute_taxes(line.tax_ids, line.price_unit, line.currency_id or self.env.company.currency_id, line.quantity, line.product_id, None, line.delivery_id.order_id.tax_mode)
            line.price_subtotal, line.price_total = sign * res["total_excluded"], sign * res["total_included"]


class TailorOrder(models.Model):
    _inherit = "tailor.order"

    def _deliver(self, garments, lines, received_by=""):
        """Hand over garments and products: one delivery, one invoice, stock and commission."""
        self.ensure_one()
        compat.check_access(self, "write")
        self.env.cr.execute("UPDATE tailor_order SET write_date = write_date WHERE id = %s", [self.id])
        order = self.sudo()
        garments, lines = garments.sudo(), lines.sudo()
        order.invalidate_recordset()
        (garments | lines.garment_id).invalidate_recordset(["state", "billed"])
        if order.state not in ("confirmed", "part"):
            raise UserError(self.env._("%s is not open.", self.name))
        if not garments and not lines:
            raise UserError(self.env._("Choose what is handed over."))
        wrong = garments.filtered(lambda g: g.state != "ready" or g.order_id != order)
        if wrong:
            raise UserError(self.env._("%s is not ready yet.", wrong[0].display_name))
        # Charges for a garment go with it.
        lines |= order.line_ids.filtered(lambda l: l.garment_id in garments and not l.billed and not l.cancelled)
        if lines.filtered(lambda l: l.billed or l.cancelled or l.order_id != order):
            raise UserError(self.env._("One of these lines was already delivered."))
        items = order._items(garments.filtered(lambda g: not g.billed), lines)
        items += [(g, "again", g.type_id.product_id, self.env["account.tax"].sudo(), 0.0, g.quantity, self.env._("%s, handed over again", g._bill_text().splitlines()[0])) for g in garments if g.billed]
        today = order.branch_id._today()
        delivery = self.env["tailor.delivery"].sudo().create({"order_id": order.id, "date": today, "received_by": received_by})
        delivery._book(items)
        order.branch_id._stock_out([(l.product_id, l.quantity) for l in lines if l.kind == "product"], delivery.name, usage="customer")
        lines.write({"billed": True})
        garments.write({"state": "delivered", "billed": True, "delivered_date": today, "stage_id": self.env["tailor.stage"]._special("delivered", order.company_id).id})
        order._refresh_state()
        order._reconcile()
        self.env["tailor.earning"]._from_delivery(delivery)
        order.message_post(body=self.env._("%(name)s: %(pieces)s piece(s), %(amount)s.", name=delivery.name, pieces=delivery.piece_count, amount=order.branch_id._money(delivery.amount_total)))
        return delivery.with_env(self.env)

    def _check_debt(self):
        """The counter hands over unpaid garments only up to the limit of the customer."""
        self.ensure_one()
        if self.env.su or self.env.user.has_group(MANAGER):
            return
        client = self.client_id.sudo()
        due = sum(client.order_ids.mapped("due"))
        if self.currency_id.compare_amounts(due, client.pay_later_limit) > 0:
            raise UserError(self.env._("%(amount)s is still to pay. %(client)s may owe up to %(limit)s. Take the payment, or ask a manager.", amount=self.branch_id._money(due),
                                       client=client.name, limit=self.branch_id._money(client.pay_later_limit)))

    def _refund(self, garment, percent, reason, journal=None):
        """Credit note for a delivered garment, whole or in part."""
        self.ensure_one()
        need(self.env, MANAGER, self.env._("Only a manager can refund a garment."))
        order, garment = self.sudo(), garment.sudo()
        if garment.state != "delivered" or not garment.billed:
            raise UserError(self.env._("Only a delivered garment can be refunded."))
        if percent <= 0 or float_compare(garment.refunded_percent + percent, 100.0, precision_digits=4) > 0:
            raise UserError(self.env._("You can refund up to %s%% of this garment.", "%g" % (100 - garment.refunded_percent)))
        sold = self.env["tailor.delivery.line"].sudo().search([("garment_id", "=", garment.id), ("delivery_id.kind", "=", "out"), ("part", "in", ("make", "fabric"))])
        if not sold:
            raise UserError(self.env._("%s was not billed, so there is nothing to give back.", garment.display_name))
        delivery = self.env["tailor.delivery"].sudo().create({"order_id": order.id, "kind": "back", "date": order.branch_id._today(), "note": reason})
        delivery._book([(garment, line.part, line.product_id, line.tax_ids, order._net(line.price_unit, 100 - percent), line.quantity, self.env._("Refund: %s", line.name.splitlines()[0])) for line in sold])
        garment.refunded_percent += percent
        if float_compare(garment.refunded_percent, 100.0, precision_digits=4) >= 0:
            garment.state = "refunded"
        order._reconcile()
        self.env["tailor.earning"]._from_delivery(delivery)
        order._refresh_state()
        back = -order.balance
        if journal and order.currency_id.compare_amounts(back, 0) > 0:
            order._register_payment(min(back, -delivery.amount_total), journal, inbound=False, reference=reason or "")
        return delivery.with_env(self.env)

    def _cancel(self, garments, lines, charge=0.0, reason=""):
        """Cancel garments and products that were not delivered. A charge may be kept; what was paid too much can be given back."""
        self.ensure_one()
        compat.check_access(self, "write")
        order, garments, lines = self.sudo(), garments.sudo(), lines.sudo()
        if order.state in ("done", "cancelled"):
            raise UserError(self.env._("%s is closed.", self.name))
        if garments.filtered(lambda g: g.billed or g.state in ("delivered", "cancelled", "refunded") or g.order_id != order) or lines.filtered(lambda l: l.billed or l.cancelled or l.order_id != order):
            raise UserError(self.env._("Something you chose was already billed or cancelled. A garment that came back is delivered again or refunded."))
        if not garments and not lines:
            raise UserError(self.env._("Choose what to cancel."))
        if charge < 0:
            raise UserError(self.env._("A charge can't be negative."))
        if order.state == "draft":
            if order.garment_ids - garments or order.line_ids - lines:
                raise UserError(self.env._("%s is still new. Remove what is not wanted from the order instead.", self.name))
            order.state = "confirmed" if charge else "cancelled"
        lines |= order.line_ids.filtered(lambda l: l.garment_id in garments and not l.billed and not l.cancelled)
        garments.task_ids.filtered(lambda t: t.state != "done").with_context(tailor_quiet=True).unlink()
        garments.trial_ids.filtered(lambda t: t.state == "planned").write({"state": "skipped"})
        garments.write({"state": "cancelled", "stage_id": False})
        lines.write({"cancelled": True})
        if charge:
            order.client_id._contact()
            line = self.env["tailor.order.line"].sudo().create({
                "order_id": order.id, "kind": "charge", "name": self.env._("Cancellation: %s", ", ".join(g._short() for g in garments[:5]) or order.name), "price_unit": charge, "quantity": 1})
            order._deliver(garments.browse(), line)
        order._refresh_state()
        what = ", ".join(garments.mapped("display_name") + lines.mapped("name"))
        order.message_post(body=self.env._("Cancelled: %(what)s. %(reason)s", what=what, reason=reason or ""))


class TailorGarment(models.Model):
    _inherit = "tailor.garment"

    def _split_delivered(self, pieces):
        """Some pieces of a delivered line came back: they get their own line, already billed."""
        self.ensure_one()
        if self.refunded_percent:
            raise UserError(self.env._("Part of %s was refunded, so take the whole line back.", self.display_name))
        g = self.sudo()
        g.state = "work"
        g.order_id._refresh_state()  # open again, so the new line may be added
        new = g._split(pieces)
        delivered = self.env["tailor.stage"]._special("delivered", g.company_id)
        g.write({"state": "delivered", "stage_id": delivered.id})
        new.sudo().write({"billed": True, "delivered_date": g.delivered_date})
        for line in self.env["tailor.delivery.line"].sudo().search([("garment_id", "=", g.id), ("part", "in", ("make", "fabric"))]):
            share = pieces / (g.quantity + pieces)
            part = line.quantity * share if line.part == "fabric" else pieces
            line.copy({"garment_id": new.id, "quantity": part, "delivery_id": line.delivery_id.id})
            line.quantity -= part
        return new.sudo()
