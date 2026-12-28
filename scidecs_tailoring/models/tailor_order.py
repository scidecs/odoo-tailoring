# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import float_round
from odoo.tools.misc import format_date

from . import compat
from .account import NOT_PAID
from .tailor_branch import COUNTER, MANAGER, need

OPEN = ("confirmed", "part")
STATES = [("draft", "New"), ("confirmed", "In Work"), ("part", "Partly Delivered"), ("done", "Delivered"), ("cancelled", "Cancelled")]


class TailorOrder(models.Model):
    """What a customer ordered: garments for one or many people, products and charges, payments and deliveries."""
    _name = "tailor.order"
    _description = "Tailoring Order"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date desc, id desc"
    _rec_names_search = ["name", "client_id.name", "client_id.phone"]
    _check_company_auto = True

    name = fields.Char(string="Order No.", required=True, readonly=True, copy=False, default="New", index=True)
    kind = fields.Selection([("tailor", "Made to Measure"), ("bulk", "Bulk or Uniform"), ("counter", "Counter Sale")], string="Type", required=True, default="tailor")
    client_id = fields.Many2one("tailor.client", string="Customer", required=True, check_company=True, index=True, ondelete="restrict", tracking=True,
                                domain="[('parent_id', '=', False)]")
    phone = fields.Char(related="client_id.phone")
    branch_id = fields.Many2one("tailor.branch", string="Shop", required=True, check_company=True, index=True, default=lambda self: self.env["tailor.branch"]._get())
    company_id = fields.Many2one(related="branch_id.company_id", store=True, index=True, precompute=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    state = fields.Selection(STATES, string="Status", required=True, default="draft", readonly=True, copy=False, tracking=True, index=True)
    date = fields.Date(string="Ordered", required=True, default=lambda self: compat.today(self))
    promised_date = fields.Date(string="Promised", compute="_compute_promised_date", store=True, readonly=False, precompute=True, tracking=True, index=True)
    trial_date = fields.Date(string="Trial", compute="_compute_trial_date", store=True, readonly=False, precompute=True)
    load = fields.Integer(string="Already Promised That Day", compute="_compute_load")
    urgent = fields.Boolean(tracking=True)
    urgent_percent = fields.Float(string="Urgent Extra (%)", compute="_compute_urgent_percent", store=True, readonly=False, precompute=True)
    discount = fields.Float(string="Discount (%)", tracking=True, copy=False, help="On garments, fabric and products, not on charges.")
    staff_id = fields.Many2one("tailor.staff", string="Taken By", check_company=True)
    note = fields.Text()
    garment_ids = fields.One2many("tailor.garment", "order_id", string="Garments", copy=True)
    line_ids = fields.One2many("tailor.order.line", "order_id", string="Products and Charges", copy=True)
    delivery_ids = fields.One2many("tailor.delivery", "order_id", string="Deliveries")
    payment_ids = fields.One2many("account.payment", "tailor_order_id", string="Payments", readonly=True)
    tax_mode = fields.Char(readonly=True, copy=False)

    piece_count = fields.Integer(string="Pieces", compute="_compute_pieces")
    ready_count = fields.Integer(string="Ready", compute="_compute_pieces")
    delivered_count = fields.Integer(string="Delivered", compute="_compute_pieces")
    delivery_count = fields.Integer(compute="_compute_pieces")
    has_lines = fields.Boolean(compute="_compute_has_lines")
    warning = fields.Text(compute="_compute_warning")

    amount_open = fields.Monetary(string="Not Delivered Yet", compute="_compute_amounts", store=True)
    amount_billed = fields.Monetary(string="Invoiced", compute="_compute_amounts", store=True)
    amount_tax = fields.Monetary(string="Tax", compute="_compute_amounts", store=True)
    amount_total = fields.Monetary(string="Total", compute="_compute_amounts", store=True, tracking=True)
    amount_paid = fields.Monetary(string="Paid", compute="_compute_balance", store=True)
    due = fields.Monetary(string="Due Now", compute="_compute_balance", store=True, help="Delivered and not paid.")
    balance = fields.Monetary(string="Still to Pay", compute="_compute_balance", store=True)
    advance_wanted = fields.Monetary(string="Usual Advance", compute="_compute_advance_wanted")

    @api.constrains("discount", "urgent_percent")
    def _check_percent(self):
        for order in self:
            if not 0 <= order.discount <= 100 or order.urgent_percent < 0:
                raise ValidationError(self.env._("A discount is between 0 and 100 percent."))

    @api.constrains("date", "promised_date")
    def _check_dates(self):
        for order in self:
            if order.promised_date and order.promised_date < order.date:
                raise ValidationError(self.env._("The promised date is before the order date."))

    # One method per field, so giving one date does not leave the other empty.
    @api.depends("branch_id", "date")
    def _compute_promised_date(self):
        for order in self:
            order.promised_date = order.promised_date or (order.date and order.date + timedelta(days=order.branch_id.delivery_days))

    @api.depends("promised_date", "branch_id")
    def _compute_trial_date(self):
        for order in self:
            day = order.promised_date and order.promised_date - timedelta(days=order.branch_id.trial_days)
            order.trial_date = order.trial_date or (day and max(day, order.date or day))

    @api.depends("branch_id")
    def _compute_urgent_percent(self):
        for order in self:
            order.urgent_percent = order.branch_id.urgent_percent

    @api.depends("promised_date", "branch_id")
    def _compute_load(self):
        for order in self:
            order.load = sum(self.env["tailor.garment"].sudo().search([
                ("promised_date", "=", order.promised_date), ("branch_id", "=", order.branch_id.id), ("state", "in", ("work", "ready")),
                ("order_id", "!=", order._origin.id or 0)]).mapped("quantity")) if order.promised_date else 0

    @api.depends("garment_ids.state", "garment_ids.quantity", "delivery_ids")
    def _compute_pieces(self):
        for order in self:
            garments = order.garment_ids.filtered(lambda g: g.state != "cancelled")
            order.piece_count = sum(garments.mapped("quantity"))
            order.ready_count = sum(garments.filtered(lambda g: g.state == "ready").mapped("quantity"))
            order.delivered_count = sum(garments.filtered(lambda g: g.state in ("delivered", "refunded")).mapped("quantity"))
            order.delivery_count = len(order.delivery_ids)

    @api.depends("line_ids.billed", "line_ids.cancelled")
    def _compute_has_lines(self):
        for order in self:
            order.has_lines = bool(order.line_ids.filtered(lambda l: not l.billed and not l.cancelled))

    @api.depends("garment_ids.set_id", "garment_ids.type_id", "garment_ids.set_missing", "garment_ids.fabric_from", "garment_ids.fabric_short", "garment_ids.state")
    def _compute_warning(self):
        for order in self:
            notes, garments = [], order.garment_ids.filtered(lambda g: g.type_id and g.state in ("draft", "work"))
            bare = garments.filtered(lambda g: g.set_missing)
            if bare:
                notes.append(self.env._("No measurements yet for %s garment(s): %s.", len(bare), ", ".join(g._short() for g in bare[:5])))
            for garment in garments.filtered("fabric_short")[:5]:
                notes.append(self.env._("Not enough fabric for %s.", garment._short()))
            order.warning = "\n".join(notes) or False

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            branch = self.env["tailor.branch"].browse(vals.get("branch_id")) or self.env["tailor.branch"]._get()
            if not self.env.su:
                for key in self.OWN & set(vals):
                    vals.pop(key)
            if vals.get("name", "New") == "New":
                vals["name"] = self.env["ir.sequence"].with_company(branch.company_id).next_by_code("tailor.order") or "New"
            vals["tax_mode"] = compat.document_tax_mode(branch.company_id.sudo())
        orders = super().create(vals_list)
        orders._guard()
        return orders

    OWN = {"state", "name", "tax_mode", "amount_open", "amount_billed", "amount_total", "amount_tax", "amount_paid", "balance", "due", "company_id"}

    def write(self, vals):
        if not self.env.su:
            if self.OWN & set(vals):
                raise AccessError(self.env._("Use the buttons on the order."))
            if {"client_id", "branch_id", "kind"} & set(vals) and any(o.state != "draft" for o in self):
                raise UserError(self.env._("The customer and shop of a confirmed order can't change."))
            if {"discount", "urgent", "urgent_percent", "garment_ids", "line_ids", "date"} & set(vals):
                self._check_open()
        res = super().write(vals)
        if {"discount", "urgent_percent"} & set(vals):
            self._guard()
        return res

    @api.ondelete(at_uninstall=False)
    def _unlink_except_draft(self):
        for order in self:
            if order.state != "draft" or order.sudo().payment_ids:
                raise UserError(self.env._("%s was confirmed. Cancel it instead.", order.name))

    def _check_open(self):
        for order in self:
            if order.state in ("done", "cancelled"):
                raise UserError(self.env._("%s is closed.", order.name))

    def _guard(self):
        """The counter gives discounts up to the limit of the shop; more needs a manager."""
        if not self.env.su and not self.env.user.has_group(MANAGER):
            self.garment_ids._guard()
            self.line_ids._guard()

    # ------------------------------------------------------------------ amounts
    def _net(self, price, *discounts):
        digits = self.env["decimal.precision"].precision_get("Product Price")
        for discount in discounts:
            price *= 1 - discount / 100.0
        return float_round(price, precision_digits=digits)

    def _items(self, garments=None, lines=None):
        """What is billed, as (record, part, product, taxes, unit price, quantity, text). Default: everything not billed yet."""
        self.ensure_one()
        if garments is None and lines is None:
            garments = self.garment_ids.filtered(lambda g: not g.billed and g.state != "cancelled" and g.type_id)
            lines = self.line_ids.filtered(lambda l: not l.billed and not l.cancelled and l.product_id)
        out = []
        for g in (garments or self.env["tailor.garment"]).sorted(lambda g: (g.sequence, g.id or g._origin.id or 0)):
            out.append((g, "make", g.type_id.sudo().product_id, g.tax_ids, g.net_unit, g.quantity, g._bill_text()))
            if g.fabric_from == "stock" and g.fabric_id and g.fabric_net and g.fabric_planned:
                out.append((g, "fabric", g.fabric_id, g.fabric_tax_ids, g.fabric_net, g.fabric_planned, self.env._("Fabric for %(garment)s: %(fabric)s", garment=g._short(), fabric=g.fabric_id.sudo().display_name)))
        for l in (lines or self.env["tailor.order.line"]).sorted(lambda l: (l.sequence, l.id or l._origin.id or 0)):
            out.append((l, "line", l.product_id, l.tax_ids, l.net_unit, l.quantity, l._bill_text()))
        return out

    def _totals(self, items):
        """Odoo's own invoice tax engine, so the invoice gives the same figures."""
        self.ensure_one()
        if not items:
            return 0.0, 0.0, 0.0
        return compat.tax_totals([(rec, product, taxes, unit, qty) for rec, _part, product, taxes, unit, qty, _text in items],
                                 self.client_id.sudo().partner_id, self.currency_id or self.env.company.currency_id, self.company_id or self.env.company, self.tax_mode)

    @api.depends("client_id.partner_id", "garment_ids.net_unit", "garment_ids.quantity", "garment_ids.tax_ids", "garment_ids.fabric_net", "garment_ids.fabric_planned", "garment_ids.fabric_id",
                 "garment_ids.fabric_from", "garment_ids.fabric_tax_ids", "garment_ids.state", "garment_ids.billed", "garment_ids.sequence", "garment_ids.type_id",
                 "line_ids.net_unit", "line_ids.quantity", "line_ids.tax_ids", "line_ids.product_id", "line_ids.billed", "line_ids.cancelled", "line_ids.sequence",
                 "delivery_ids.amount_total", "delivery_ids.amount_tax")
    def _compute_amounts(self):
        for order in self:
            _untaxed, tax, total = order._totals(order._items())
            order.amount_open = total
            order.amount_billed = sum(order.delivery_ids.mapped("amount_total"))
            order.amount_tax = tax + sum(order.delivery_ids.mapped("amount_tax"))
            order.amount_total = order.amount_open + order.amount_billed

    def _live_payments(self):
        return self.sudo().payment_ids.filtered(lambda p: p.state not in NOT_PAID)

    def _party_lines(self):
        """Receivable lines of the payments and invoices of this order."""
        moves = self.sudo().delivery_ids.invoice_id.filtered(lambda m: m.state == "posted")
        return self._live_payments()._tailor_party_line() | moves.line_ids.filtered(lambda l: l.account_id.account_type == "asset_receivable")

    @api.depends("amount_open", "state", "payment_ids.state", "payment_ids.amount", "payment_ids.move_id.line_ids.amount_residual",
                 "delivery_ids.invoice_id.amount_residual", "delivery_ids.invoice_id.state")
    def _compute_balance(self):
        for order in self:
            order.amount_paid = sum(p.amount if p.payment_type == "inbound" else -p.amount for p in order._live_payments())
            # The invoices also show what an accountant registered on them.
            rest = sum(order._party_lines().mapped("amount_residual"))
            order.due = max(rest, 0.0)
            order.balance = rest + (order.amount_open if order.state != "cancelled" else 0.0)

    @api.depends("amount_total", "branch_id")
    def _compute_advance_wanted(self):
        for order in self:
            order.advance_wanted = order.currency_id.round(order.amount_total * order.branch_id.advance_percent / 100.0) if order.currency_id else 0.0

    # ------------------------------------------------------------------ steps
    def _refresh_state(self):
        for order in self.sudo():
            if order.state in ("draft", "cancelled"):
                continue
            garments, lines = order.garment_ids, order.line_ids.filtered(lambda l: not l.cancelled)
            left = garments.filtered(lambda g: g.state in ("work", "ready")) or lines.filtered(lambda l: not l.billed)
            gone = garments.filtered(lambda g: g.state in ("delivered", "refunded") or g.billed) or lines.filtered("billed")
            state = ("part" if left else "done") if gone else ("confirmed" if left else "cancelled")
            if order.state != state:
                order.state = state

    def action_confirm(self):
        """Give every garment its tag and its steps in the workshop."""
        compat.check_access(self, "write")
        for order in self:
            if order.state != "draft":
                raise UserError(self.env._("%s is already confirmed.", order.name))
            if not order.garment_ids and not order.line_ids:
                raise UserError(self.env._("Add a garment or a product first."))
            order.client_id._contact()
            order.sudo().state = "confirmed"
            order.garment_ids._start()
            order._refresh_state()
        return True

    def action_draft(self):
        """Back to New while nothing was started or paid."""
        for order in self:
            if order.state not in ("confirmed", "cancelled") or order.sudo().delivery_ids or order._live_payments() or order.sudo().garment_ids.task_ids.filtered(lambda t: t.state != "todo"):
                raise UserError(self.env._("Work was started or money was paid, so %s can't go back to New.", order.name))
            garments = order.sudo().garment_ids
            garments.task_ids.with_context(tailor_quiet=True).unlink()
            garments.trial_ids.unlink()
            garments.write({"state": "draft", "stage_id": False})
            order.sudo().line_ids.write({"cancelled": False})
            order.sudo().state = "draft"

    def _wizard(self, name, model, **context):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "name": name, "res_model": model, "view_mode": "form", "target": "new",
                "context": dict({"default_order_id": self.id}, **{"default_" + k: v for k, v in context.items()})}

    def action_pay(self):
        return self._wizard(self.env._("Payment"), "tailor.payment")

    def action_deliver(self):
        if self.state == "draft":
            self.action_confirm()
        return self._wizard(self.env._("Deliver"), "tailor.deliver")

    def action_cancel(self):
        return self._wizard(self.env._("Cancel"), "tailor.cancel")

    def action_bulk(self):
        return self._wizard(self.env._("Add Sizes or People"), "tailor.bulk")

    def action_give_work(self):
        self.ensure_one()
        return self.garment_ids.action_give_work()

    def _list(self, name, model, **context):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "name": name, "res_model": model, "view_mode": "list,form", "domain": [("order_id", "=", self.id)], "context": context}

    def action_view_garments(self):
        return self._list(self.env._("Garments"), "tailor.garment")

    def action_view_deliveries(self):
        return self._list(self.env._("Deliveries"), "tailor.delivery")

    def action_print(self):
        return self.env.ref("scidecs_tailoring.report_slip").report_action(self)

    def action_print_tags(self):
        return self.garment_ids.action_print_tags()

    def action_print_cards(self):
        return self.garment_ids.action_print_card()

    # ------------------------------------------------------------------ WhatsApp, only opened: the user presses send
    def _message(self, template, garments, day=None):
        self.ensure_one()
        values = {"name": self.client_id.name, "order": self.name, "shop": self.branch_id.name, "garment": ", ".join(garments.type_id.mapped("name")) or self.env._("your order"),
                  "date": format_date(self.env, day or self.promised_date) if (day or self.promised_date) else "", "balance": self.branch_id._money(max(self.balance, 0.0))}
        for key, value in values.items():
            template = template.replace("{%s}" % key, value or "")
        return self.client_id._whatsapp(template)

    def action_whatsapp_ready(self):
        self.ensure_one()
        return self._message(self.branch_id.ready_text, self.garment_ids.filtered(lambda g: g.state == "ready"))

    def action_whatsapp(self):
        self.ensure_one()
        return self.client_id._whatsapp(self.env._("Hello %(name)s, about your order %(order)s at %(shop)s:", name=self.client_id.name, order=self.name, shop=self.branch_id.name))

    # ------------------------------------------------------------------ payments
    def _register_payment(self, amount, journal, inbound=True, reference=""):
        self.ensure_one()
        compat.check_access(self, "write")
        if self.state == "draft":
            raise UserError(self.env._("Confirm the order first."))
        limit = max(self.balance if inbound else -self.balance, 0.0)
        if self.currency_id.compare_amounts(amount, limit) > 0:
            raise UserError(self.env._("Only %(amount)s is open on %(order)s.", amount=self.branch_id._money(limit), order=self.name)
                            if inbound else self.env._("Only %s can be given back.", self.branch_id._money(limit)))
        payment = self.branch_id._pay(self.client_id._contact(), amount, journal, " ".join(filter(None, [self.name, reference])), inbound=inbound, tailor_order_id=self.id)
        self.message_post(body=self.env._("Payment of %(amount)s recorded (%(journal)s).", amount=self.branch_id._money(amount), journal=journal.sudo().name)
                          if inbound else self.env._("%s given back.", self.branch_id._money(amount)))
        self._reconcile()
        return payment

    def _reconcile(self):
        for order in self.sudo():
            lines = order._party_lines().filtered(lambda l: not l.reconciled and l.parent_state == "posted")
            for account in lines.account_id:
                todo = lines.filtered(lambda l: l.account_id == account)
                if any(l.balance > 0 for l in todo) and any(l.balance < 0 for l in todo):
                    todo.reconcile()


class TailorOrderLine(models.Model):
    """A product sold, a charged alteration or another charge."""
    _name = "tailor.order.line"
    _description = "Product or Charge"
    _order = "order_id, sequence, id"
    _check_company_auto = True

    order_id = fields.Many2one("tailor.order", required=True, ondelete="cascade", index=True, check_company=True)
    company_id = fields.Many2one(related="order_id.company_id", store=True, index=True, precompute=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    sequence = fields.Integer(default=10)
    kind = fields.Selection([("product", "Product"), ("alteration", "Alteration"), ("charge", "Charge")], string="Type", required=True, default="product")
    garment_id = fields.Many2one("tailor.garment", string="Garment", readonly=True, copy=False, index=True, ondelete="cascade")
    product_id = fields.Many2one("product.product", string="Product", check_company=True, ondelete="restrict", compute="_compute_product_id", store=True, readonly=False,
                                 precompute=True, domain="[('sale_ok', '=', True)]")
    name = fields.Char(string="Description", compute="_compute_name", store=True, readonly=False, required=True, precompute=True)
    quantity = fields.Float(string="Qty", default=1.0, required=True, digits=compat.QTY_DIGITS)
    uom_id = fields.Many2one(related="product_id.uom_id", string="Unit")
    price_unit = fields.Monetary(string="Price", compute="_compute_price_unit", store=True, readonly=False, precompute=True)
    discount = fields.Float(string="Disc. %", digits="Discount", copy=False)
    tax_ids = fields.Many2many("account.tax", string="Taxes", compute="_compute_tax_ids", store=True, readonly=False, precompute=True, check_company=True,
                               domain="[('type_tax_use', '=', 'sale'), ('company_id', '=', company_id)]")
    net_unit = fields.Float(string="Net Price", compute="_compute_net_unit", store=True, digits=(16, 6))
    price_total = fields.Monetary(string="Amount", compute="_compute_price_total", store=True)
    billed = fields.Boolean(string="Delivered", readonly=True, copy=False)
    cancelled = fields.Boolean(readonly=True, copy=False)

    compat.sql_constraints(locals(), ("numbers", "CHECK(quantity > 0 AND price_unit >= 0 AND discount >= 0 AND discount <= 100)",
                                      "Quantities must be above zero, prices not negative, and discounts between 0 and 100."))

    # One method per field: from Odoo 20, giving a value for one field leaves the others of the same method empty.
    @api.depends("kind")
    def _compute_product_id(self):
        for line in self:
            if line.kind == "product":
                line.product_id = line.product_id
            else:
                line.product_id = self.env.ref("scidecs_tailoring.product_alteration" if line.kind == "alteration" else "scidecs_tailoring.product_charge")

    @api.depends("product_id", "kind")
    def _compute_name(self):
        for line in self:
            line.name = line.product_id.display_name if line.product_id and line.kind == "product" else line.name or line.product_id.name or ""

    @api.depends("product_id", "kind")
    def _compute_price_unit(self):
        for line in self:
            line.price_unit = line._list_price() if line.kind == "product" else line.price_unit or 0.0

    @api.depends("product_id", "kind")
    def _compute_tax_ids(self):
        for line in self:
            company = line.order_id.company_id or self.env.company
            taxes = line.product_id.sudo().taxes_id if line.kind == "product" else (line.order_id.branch_id or self.env["tailor.branch"]._get()).sudo().charge_tax_ids
            line.tax_ids = taxes.filtered(lambda t: t.company_id == company)

    def _list_price(self):
        return self.product_id.sudo().with_company(self.order_id.company_id or self.env.company).lst_price if self.product_id else 0.0

    @api.depends("price_unit", "discount", "order_id.discount", "kind")
    def _compute_net_unit(self):
        for line in self:
            line.net_unit = line.order_id._net(line.price_unit, line.discount, line.order_id.discount if line.kind == "product" else 0.0)

    @api.depends("net_unit", "quantity", "tax_ids", "order_id.tax_mode")
    def _compute_price_total(self):
        for line in self:
            line.price_total = compat.compute_taxes(line.tax_ids, line.net_unit, line.currency_id or self.env.company.currency_id, line.quantity, line.product_id,
                                                    None, line.order_id.tax_mode)["total_included"]

    def _bill_text(self):
        self.ensure_one()
        return "%s, %s" % (self.name, self.garment_id._short()) if self.garment_id else self.name or ""

    @api.constrains("product_id")
    def _check_product(self):
        if any(not line.product_id for line in self):
            raise ValidationError(self.env._("Choose what is sold on every line."))

    def _guard(self):
        if self.env.su or self.env.user.has_group(MANAGER):
            return
        for line in self.filtered(lambda l: l.kind == "product" and not l.billed):
            normal = line._list_price()
            if normal > 0 and (1 - line.net_unit / normal) * 100 > line.order_id.branch_id.discount_limit + 0.005:
                raise AccessError(self.env._("You may give up to %(limit)s%% off. Ask a manager for more on %(item)s.", limit="%g" % line.order_id.branch_id.discount_limit, item=line.name))

    def _check_change(self):
        self.order_id._check_open()
        if any(line.billed or line.cancelled for line in self):
            raise UserError(self.env._("This line was already delivered or cancelled."))

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                for key in ("billed", "cancelled", "net_unit", "price_total", "garment_id"):
                    vals.pop(key, None)
        lines = super().create(vals_list)
        lines.order_id._check_open()
        lines._guard()
        return lines

    def write(self, vals):
        if not self.env.su:
            if {"billed", "cancelled", "net_unit", "price_total", "garment_id", "order_id"} & set(vals):
                raise AccessError(self.env._("Use the buttons on the order."))
            self._check_change()
        res = super().write(vals)
        if {"price_unit", "discount", "product_id", "kind"} & set(vals):
            self._guard()
        return res

    def unlink(self):
        if not self.env.su:
            self._check_change()
        orders = self.order_id
        res = super().unlink()
        orders.exists()._refresh_state()
        return res
