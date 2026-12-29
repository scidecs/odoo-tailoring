# -*- coding: utf-8 -*-
import calendar
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools.misc import format_date

from . import compat

SOLD = [("piece", "Piece Work"), ("sale", "Orders Taken"), ("deduct", "Deductions")]


class TailorPayPlan(models.Model):
    """How someone is paid. One plan can serve many people; the salary is set per person."""
    _name = "tailor.pay.plan"
    _description = "Pay Plan"
    _order = "sequence, name"
    _check_company_auto = True

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    terms = fields.Selection([("piece", "Per Piece"), ("salary", "Fixed Salary"), ("both", "Salary and Per Piece")], required=True, default="piece")
    minimum = fields.Monetary(string="At Least per Month", help="If salary and piece work together are lower, the difference is added.")
    sale_percent = fields.Float(string="Commission on Orders Taken (%)", help="Of what was delivered, before tax, for the person who took the order.")
    rate_ids = fields.One2many("tailor.pay.rate", "plan_id", string="Piece Rates", copy=True)
    staff_ids = fields.One2many("tailor.staff", "plan_id", string="People")

    @api.constrains("minimum", "sale_percent")
    def _check_plan(self):
        for plan in self:
            if not 0 <= plan.sale_percent <= 100 or plan.minimum < 0:
                raise ValidationError(self.env._("Percentages go from 0 to 100, and amounts can't be negative."))

    def _rate_for(self, garment_type, stage):
        """The rate that fits best: garment and step, then garment, then step, then all."""
        self.ensure_one()
        fits = self.rate_ids.filtered(lambda r: (not r.type_ids or garment_type in r.type_ids) and (not r.stage_ids or stage in r.stage_ids))
        return fits.sorted(lambda r: (not r.type_ids, not r.stage_ids, r.sequence, r.id))[:1]


class TailorPayRate(models.Model):
    _name = "tailor.pay.rate"
    _description = "Piece Rate"
    _order = "plan_id, sequence, id"

    plan_id = fields.Many2one("tailor.pay.plan", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="plan_id.company_id", store=True, index=True)
    sequence = fields.Integer(default=10)
    type_ids = fields.Many2many("tailor.garment.type", string="Garments", domain="[('company_id', '=', company_id)]", help="Empty: every garment.")
    stage_ids = fields.Many2many("tailor.stage", string="Steps", domain="[('kind', 'in', ('work', 'alteration')), ('company_id', '=', company_id)]", help="Empty: every step.")
    pay = fields.Selection([("fixed", "Amount per Piece"), ("percent", "Percent of Making Price")], required=True, default="fixed")
    value = fields.Float(required=True)

    @api.constrains("value", "pay")
    def _check_value(self):
        if any(r.value < 0 or (r.pay == "percent" and r.value > 100) for r in self):
            raise ValidationError(self.env._("Check the piece rates."))


class TailorEarning(models.Model):
    """One earning of one person: a finished step, a commission or a deduction."""
    _name = "tailor.earning"
    _description = "Earning"
    _order = "date desc, id desc"
    _check_company_auto = True

    staff_id = fields.Many2one("tailor.staff", string="Person", required=True, readonly=True, index=True, ondelete="restrict", check_company=True)
    user_id = fields.Many2one(related="staff_id.user_id", store=True, index=True)
    company_id = fields.Many2one(related="staff_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    date = fields.Date(required=True, readonly=True, index=True)
    kind = fields.Selection(SOLD, string="Type", required=True, readonly=True)
    name = fields.Char(string="For", readonly=True)
    task_id = fields.Many2one("tailor.task", readonly=True, index=True, ondelete="set null")
    garment_id = fields.Many2one("tailor.garment", readonly=True, index=True, ondelete="set null")
    type_id = fields.Many2one("tailor.garment.type", string="Garment Type", readonly=True, ondelete="set null")
    stage_id = fields.Many2one("tailor.stage", string="Step", readonly=True, ondelete="set null")
    delivery_id = fields.Many2one("tailor.delivery", readonly=True, index=True, ondelete="set null")
    quantity = fields.Float(string="Pieces", readonly=True, digits=(16, 2))
    rate = fields.Char(readonly=True)
    amount = fields.Monetary(string="Earned", readonly=True)
    statement_id = fields.Many2one("tailor.pay.statement", readonly=True, index=True, ondelete="set null")

    @api.model
    def _from_task(self, task):
        person = task.staff_id.sudo()
        if not person:
            return self
        plan, amount, label = person.plan_id, 0.0, ""
        if task.pay == "rate":
            amount, label = task.rate * task.quantity, "%g" % task.rate
        elif task.pay == "plan" and plan and plan.terms != "salary":
            rate = plan._rate_for(task.type_id, task.stage_id)
            if rate:
                label = "%g" % rate.value if rate.pay == "fixed" else "%g%%" % rate.value
                amount = rate.value * task.quantity if rate.pay == "fixed" else task.garment_id.net_unit * task.quantity * rate.value / 100.0
        return self.sudo().create({
            "staff_id": person.id, "date": task.done_date, "kind": "piece", "name": task.display_name, "task_id": task.id, "garment_id": task.garment_id.id, "type_id": task.type_id.id,
            "stage_id": task.stage_id.id, "quantity": task.quantity, "rate": label, "amount": task.currency_id.round(amount)})

    @api.model
    def _from_delivery(self, delivery):
        person = delivery.order_id.staff_id.sudo()
        percent = person.plan_id.sale_percent
        if not person or not percent or not delivery.amount_untaxed:
            return self
        return self.sudo().create({
            "staff_id": person.id, "date": delivery.date, "kind": "sale", "name": "%s, %s" % (delivery.order_id.name, delivery.client_id.name), "delivery_id": delivery.id,
            "quantity": 0, "rate": "%g%%" % percent, "amount": delivery.currency_id.round(delivery.amount_untaxed * percent / 100.0)})

    @api.model
    def _deduct(self, person, garment, amount, why):
        return self.sudo().create({"staff_id": person.id, "date": garment.branch_id._today(), "kind": "deduct", "name": "%s: %s" % (garment.code, why.splitlines()[0][:80]),
                                   "garment_id": garment.id, "type_id": garment.type_id.id, "amount": -garment.currency_id.round(amount)})

    def _take_back(self):
        """Undo earnings. What was already on a confirmed statement is taken off the next one."""
        for rec in self.sudo():
            if rec.statement_id.state in ("confirmed", "paid"):
                rec.copy({"amount": -rec.amount, "quantity": -rec.quantity, "statement_id": False, "task_id": False, "delivery_id": False,
                          "date": rec.staff_id.branch_id._today(), "name": self.env._("Taken back: %s", rec.name)})
                rec.write({"task_id": False, "delivery_id": False})
            else:
                rec.unlink()

    def action_drop(self):
        """Remove a deduction that was a mistake."""
        for rec in self:
            compat.check_access(rec, "unlink")
            if rec.kind != "deduct" or rec.statement_id.state in ("confirmed", "paid"):
                raise UserError(self.env._("Only a deduction that is not on a confirmed statement can be removed."))
        self.unlink()


class TailorStatement(models.Model):
    """What someone earned in a period: salary, piece work, commission, less deductions."""
    _name = "tailor.pay.statement"
    _description = "Pay Statement"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date_from desc, staff_id"
    _check_company_auto = True

    name = fields.Char(compute="_compute_name", store=True)
    staff_id = fields.Many2one("tailor.staff", string="Person", required=True, check_company=True, index=True, ondelete="restrict")
    company_id = fields.Many2one(related="staff_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    branch_id = fields.Many2one("tailor.branch", string="Shop", compute="_compute_branch_id", store=True, readonly=False, check_company=True)
    date_from = fields.Date(string="From", required=True, default=lambda self: compat.today(self) + relativedelta(months=-1, day=1))
    date_to = fields.Date(string="To", required=True, default=lambda self: compat.today(self) + relativedelta(months=-1, day=31))
    state = fields.Selection([("draft", "Draft"), ("confirmed", "Confirmed"), ("paid", "Paid")], string="Status", default="draft", required=True, readonly=True, copy=False, tracking=True)
    line_ids = fields.One2many("tailor.pay.statement.line", "statement_id", string="Earnings", copy=False)
    earning_ids = fields.One2many("tailor.earning", "statement_id", string="Work and Commission", readonly=True)
    advance_ids = fields.One2many("tailor.advance", "statement_id", string="Advances", readonly=True)
    earned = fields.Monetary(compute="_compute_totals", store=True, tracking=True)
    advances = fields.Monetary(string="Already Paid as Advance", compute="_compute_totals", store=True)
    to_pay = fields.Monetary(compute="_compute_totals", store=True)
    move_id = fields.Many2one("account.move", string="Journal Entry", readonly=True, copy=False)
    payment_id = fields.Many2one("account.payment", readonly=True, copy=False)

    @api.depends("staff_id", "date_from", "date_to")
    def _compute_name(self):
        for rec in self:
            start, end = rec.date_from, rec.date_to
            if not start or not end:
                period = ""
            elif start.day == 1 and end == start + relativedelta(day=31):
                period = format_date(self.env, start, date_format="MMMM yyyy")
            else:
                period = "%s - %s" % (format_date(self.env, start), format_date(self.env, end))
            rec.name = ", ".join(filter(None, [rec.staff_id.name, period]))

    @api.depends("staff_id")
    def _compute_branch_id(self):
        for rec in self:
            rec.branch_id = rec.staff_id.branch_id

    @api.depends("line_ids.amount", "advance_ids.amount")
    def _compute_totals(self):
        for rec in self:
            rec.earned = sum(rec.line_ids.mapped("amount"))
            rec.advances = sum(rec.advance_ids.mapped("amount"))
            rec.to_pay = rec.earned - rec.advances

    @api.constrains("staff_id", "date_from", "date_to")
    def _check_period(self):
        for rec in self:
            if rec.date_from > rec.date_to:
                raise ValidationError(self.env._("The period ends before it starts."))
            if self.search_count([("id", "!=", rec.id), ("staff_id", "=", rec.staff_id.id), ("date_from", "<=", rec.date_to), ("date_to", ">=", rec.date_from)]):
                raise ValidationError(self.env._("%s already has a statement for part of this period.", rec.staff_id.name))

    @api.ondelete(at_uninstall=False)
    def _unlink_except_draft(self):
        if any(rec.state != "draft" for rec in self):
            raise UserError(self.env._("Set the statement back to draft first."))

    def write(self, vals):
        if {"staff_id", "date_from", "date_to", "branch_id"} & set(vals) and any(rec.state != "draft" for rec in self):
            raise UserError(self.env._("Set the statement back to draft first."))
        return super().write(vals)

    def _months(self):
        """Months worked in the period, part months by days, from joining to leaving."""
        start = max(self.date_from, self.staff_id.date_joined or self.date_from)
        end = min(self.date_to, self.staff_id.date_left or self.date_to)
        months = 0.0
        while start <= end:
            days = calendar.monthrange(start.year, start.month)[1]
            stop = min(end, start.replace(day=days))
            months += ((stop - start).days + 1) / days
            start = stop + timedelta(days=1)
        return months

    def action_calculate(self):
        """Work out every automatic line again. Lines added by hand stay."""
        for rec in self:
            if rec.state != "draft":
                raise UserError(self.env._("Set the statement back to draft first."))
            staff, plan = rec.staff_id, rec.staff_id.plan_id
            if not plan:
                raise UserError(self.env._("Give %s a pay plan first.", staff.name))
            rec.line_ids.filtered(lambda l: not l.by_hand).unlink()
            rec.earning_ids.sudo().write({"statement_id": False})
            rec.advance_ids.sudo().write({"statement_id": False})
            # Older earnings that no statement took yet come along, for example what was taken back after a refund.
            entries = self.env["tailor.earning"].search([("staff_id", "=", staff.id), ("statement_id", "=", False), ("date", "<=", rec.date_to)])
            entries.sudo().write({"statement_id": rec.id})
            self.env["tailor.advance"].search([("staff_id", "=", staff.id), ("statement_id", "=", False), ("date", "<=", rec.date_to)]).sudo().write({"statement_id": rec.id})
            months, lines = rec._months(), []

            def add(kind, name, amount):
                amount = rec.currency_id.round(amount)
                if amount:
                    lines.append({"statement_id": rec.id, "kind": kind, "name": name, "amount": amount, "sequence": len(lines) + 1})
                return amount

            regular = 0.0
            if plan.terms in ("salary", "both"):
                regular += add("salary", self.env._("Salary") if months == 1 else self.env._("Salary for %s months", "%g" % round(months, 2)), staff.salary * months)
            pieces = entries.filtered(lambda e: e.kind == "piece")
            for stage in pieces.stage_id.sorted():
                for garment_type in pieces.type_id.sorted("name"):
                    part = pieces.filtered(lambda e: e.stage_id == stage and e.type_id == garment_type)
                    regular += add("piece", self.env._("%(stage)s, %(garment)s: %(count)s piece(s)", stage=stage.name, garment=garment_type.name,
                                                       count="%g" % round(sum(part.mapped("quantity")), 2)), sum(part.mapped("amount")))
            regular += add("piece", self.env._("Other piece work"), sum(pieces.filtered(lambda e: not e.stage_id or not e.type_id).mapped("amount")))
            if plan.minimum:
                add("minimum", self.env._("Up to the guaranteed minimum"), max(plan.minimum * months - regular, 0.0))
            add("sale", self.env._("Commission on orders taken"), sum(entries.filtered(lambda e: e.kind == "sale").mapped("amount")))
            for entry in entries.filtered(lambda e: e.kind == "deduct"):
                add("deduct", self.env._("Deduction: %s", entry.name), entry.amount)
            self.env["tailor.pay.statement.line"].create(lines)

    def action_confirm(self):
        """Book the earnings as an amount owed to the person."""
        for rec in self:
            if rec.state != "draft" or not rec.line_ids:
                raise UserError(self.env._("Calculate the statement first."))
            branch = rec.branch_id
            if not rec.currency_id.is_zero(rec.earned):
                account = branch.sudo().pay_account_id
                if not account:
                    raise UserError(self.env._("Choose the staff cost account of %s in Settings, Shops.", branch.name))
                partner = staff_partner = rec.staff_id._pay_partner()
                payable = staff_partner.with_company(rec.company_id).property_account_payable_id
                cost, owed = (rec.earned, 0.0) if rec.earned > 0 else (0.0, -rec.earned)
                move = self.env["account.move"].sudo().with_company(rec.company_id).create({
                    "move_type": "entry", "journal_id": branch._general_journal().id, "date": rec.date_to, "ref": rec.name, "line_ids": [
                        (0, 0, {"name": rec.name, "account_id": account.id, "partner_id": partner.id, "debit": cost, "credit": owed}),
                        (0, 0, {"name": rec.name, "account_id": payable.id, "partner_id": partner.id, "debit": owed, "credit": cost})]})
                move.action_post()
                rec.move_id = move
                rec._match(rec.advance_ids.sudo().payment_id)
            rec.state = "confirmed"

    def _match(self, payments):
        lines = (self.sudo().move_id.line_ids | payments._tailor_party_line()).filtered(
            lambda l: l.account_id.account_type == "liability_payable" and not l.reconciled)
        for account in lines.account_id:
            todo = lines.filtered(lambda l: l.account_id == account)
            if any(l.balance > 0 for l in todo) and any(l.balance < 0 for l in todo):
                todo.reconcile()

    def action_pay(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "name": self.env._("Pay"), "res_model": "tailor.staff.payment", "view_mode": "form", "target": "new",
                "context": {"default_statement_id": self.id}}

    def _pay(self, journal):
        self.ensure_one()
        if self.state != "confirmed":
            raise UserError(self.env._("Confirm the statement first."))
        if self.currency_id.compare_amounts(self.to_pay, 0) > 0:
            payment = self.branch_id._pay(self.staff_id._pay_partner(), self.to_pay, journal, self.name, inbound=False, supplier=True)
            self.payment_id = payment
            self._match(payment | self.advance_ids.sudo().payment_id)
        self.state = "paid"

    def action_draft(self):
        for rec in self:
            if rec.state != "confirmed":
                raise UserError(self.env._("Only a confirmed statement that is not paid can go back to draft."))
            if rec.move_id:
                move = rec.sudo().move_id
                move.line_ids.remove_move_reconcile()
                move.button_draft()
                move.button_cancel()
                rec.move_id = False
            rec.state = "draft"

    def action_print(self):
        return self.env.ref("scidecs_tailoring.report_statement").report_action(self)


class TailorStatementLine(models.Model):
    _name = "tailor.pay.statement.line"
    _description = "Pay Statement Line"
    _order = "statement_id, sequence, id"

    statement_id = fields.Many2one("tailor.pay.statement", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="statement_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    sequence = fields.Integer(default=100)
    kind = fields.Selection([("salary", "Salary"), ("piece", "Piece Work"), ("minimum", "Minimum"), ("sale", "Commission"), ("deduct", "Deduction"), ("other", "Other")],
                            string="Type", default="other", required=True, readonly=True)
    name = fields.Char(required=True)
    amount = fields.Monetary(required=True, help="Below zero for a deduction.")
    by_hand = fields.Boolean(compute="_compute_by_hand")

    @api.depends("kind")
    def _compute_by_hand(self):
        for line in self:
            line.by_hand = line.kind == "other"

    @api.constrains("amount", "name")
    def _check_draft(self):
        if any(line.statement_id.state != "draft" for line in self):
            raise UserError(self.env._("Set the statement back to draft first."))


class TailorAdvance(models.Model):
    _name = "tailor.advance"
    _description = "Salary Advance"
    _order = "date desc, id desc"
    _check_company_auto = True

    staff_id = fields.Many2one("tailor.staff", string="Person", required=True, readonly=True, check_company=True, ondelete="restrict", index=True)
    company_id = fields.Many2one(related="staff_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    date = fields.Date(required=True, readonly=True)
    amount = fields.Monetary(required=True, readonly=True)
    note = fields.Char()
    payment_id = fields.Many2one("account.payment", readonly=True, ondelete="restrict")
    statement_id = fields.Many2one("tailor.pay.statement", readonly=True, ondelete="set null")

    @api.ondelete(at_uninstall=False)
    def _unlink_never(self):
        raise UserError(self.env._("The money was already paid. Correct it in accounting."))
