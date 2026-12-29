# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import UserError

from ..models import compat
from ..models.tailor_branch import COUNTER, MANAGER, need
from ..models.tailor_task import PAY
from ..models.tailor_trial import REASONS

CLOSE = {"type": "ir.actions.act_window_close"}


class TailorGive(models.TransientModel):
    """Give one step of many garments to one person, in the shop or outside."""
    _name = "tailor.give"
    _description = "Give Work"

    garment_ids = fields.Many2many("tailor.garment", string="Garments", required=True, domain="[('state', '=', 'work')]")
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company)
    stage_id = fields.Many2one("tailor.stage", string="Step", required=True, help="A step the garment does not have yet is added.", domain="[('kind', 'in', ('work', 'alteration')), ('company_id', '=', company_id)]")
    staff_id = fields.Many2one("tailor.staff", string="Give To", required=True, domain="[('company_id', '=', company_id), '|', ('stage_ids', '=', False), ('stage_ids', 'in', stage_id)]")
    outside = fields.Boolean(related="staff_id.outside")
    single = fields.Boolean(compute="_compute_single")
    quantity = fields.Integer(string="Pieces", help="0: all of them.")
    due_date = fields.Date(string="Due")
    note = fields.Text(string="Instructions")

    @api.model
    def default_get(self, names):
        res = super().default_get(names)
        garments = self.env["tailor.garment"].browse((res.get("garment_ids") or [(6, 0, [])])[0][2])
        if garments:
            res["company_id"] = garments[0].company_id.id
            stages = garments.stage_id.filtered(lambda s: s.kind in ("work", "alteration"))
            if len(stages) == 1:
                res["stage_id"] = stages.id
        return res

    @api.depends("garment_ids")
    def _compute_single(self):
        for rec in self:
            rec.single = len(rec.garment_ids) == 1 and rec.garment_ids.quantity > 1

    @api.onchange("stage_id")
    def _onchange_stage_id(self):
        if self.stage_id.staff_id and not self.staff_id:
            self.staff_id = self.stage_id.staff_id

    def action_give(self):
        self.ensure_one()
        need(self.env, COUNTER, self.env._("Only the counter can give out work."))
        compat.check_access(self.garment_ids, "write")
        chosen = self.env["tailor.task"].sudo()
        for garment in self.garment_ids:
            tasks = garment.sudo().task_ids.filtered(lambda t: t.stage_id == self.stage_id and t.state != "done")
            if not tasks and not garment.sudo().task_ids.filtered(lambda t: t.stage_id == self.stage_id):
                # Not a usual step of this garment, for example embroidery on one shirt: add it.
                tasks = self.env["tailor.task"].sudo().create({"garment_id": garment.id, "stage_id": self.stage_id.id, "quantity": garment.quantity})
            if not tasks:
                raise UserError(self.env._("%(garment)s has no open step %(stage)s.", garment=garment.display_name, stage=self.stage_id.name))
            if self.single and self.quantity:
                free = tasks.filtered(lambda t: not t.staff_id) or tasks.filtered(lambda t: t.state == "todo")
                task = free[:1]
                if not task or self.quantity < 0 or self.quantity > task.quantity:
                    raise UserError(self.env._("%s piece(s) are left to give out in this step.", task.quantity or 0))
                chosen |= task if self.quantity == task.quantity else task._split(self.quantity)
            else:
                chosen |= tasks
        today = self.garment_ids[:1].branch_id._today()
        vals = {"staff_id": self.staff_id.id, "state": "doing", "given_date": today, "due_date": self.due_date, "jobwork_id": False}
        slip = self.env["tailor.jobwork"]
        if self.outside:
            slip = self.env["tailor.jobwork"].create({"staff_id": self.staff_id.id, "branch_id": self.garment_ids[:1].branch_id.id, "date": today, "due_date": self.due_date, "note": self.note})
            vals["jobwork_id"] = slip.id
        chosen.write(vals)
        self.garment_ids._refresh()
        if slip:
            return {"type": "ir.actions.act_window", "name": slip.name, "res_model": "tailor.jobwork", "view_mode": "form", "views": [[False, "form"]], "res_id": slip.id}
        return CLOSE


class TailorCut(models.TransientModel):
    _name = "tailor.cut"
    _description = "Fabric Used"

    task_id = fields.Many2one("tailor.task", required=True, readonly=True)
    garment_id = fields.Many2one(related="task_id.garment_id")
    planned = fields.Float(string="Metres Planned", related="garment_id.fabric_planned")
    used = fields.Float(string="Metres Used", required=True, digits=compat.QTY_DIGITS)

    @api.model
    def default_get(self, names):
        res = super().default_get(names)
        garment = self.env["tailor.task"].browse(res.get("task_id")).garment_id
        res["used"] = garment.fabric_used or garment.fabric_planned
        return res

    def action_done(self):
        self.ensure_one()
        self.task_id._may_work()
        if self.used < 0:
            raise UserError(self.env._("Metres can't be negative."))
        if self.task_id.garment_id.fabric_taken:
            raise UserError(self.env._("The fabric of this garment was already noted."))
        self.task_id.garment_id.sudo().fabric_used = self.used
        self.task_id.with_context(tailor_metres_known=True).action_done()
        return CLOSE


class TailorTrialResult(models.TransientModel):
    _name = "tailor.trial.result"
    _description = "Trial Result"

    trial_id = fields.Many2one("tailor.trial", required=True, readonly=True)
    garment_id = fields.Many2one(related="trial_id.garment_id")
    company_id = fields.Many2one(related="trial_id.company_id")
    currency_id = fields.Many2one(related="company_id.currency_id")
    result = fields.Selection([("ok", "Fits, carry on"), ("change", "Something to change"), ("skipped", "No trial needed")], required=True, default="ok")
    what = fields.Text(string="What to Change")
    staff_id = fields.Many2one("tailor.staff", string="Altered By", domain="[('company_id', '=', company_id)]")
    charge = fields.Monetary(string="Charge", help="Before tax. 0: free.")
    again = fields.Date(string="Next Trial")

    def action_save(self):
        self.ensure_one()
        need(self.env, COUNTER, self.env._("Only the counter records trials."))
        trial, garment = self.trial_id, self.garment_id
        compat.check_access(garment, "write")
        if trial.state != "planned":
            raise UserError(self.env._("The result of this trial is already recorded."))
        if self.result == "change" and not self.what:
            raise UserError(self.env._("Write what has to be changed."))
        trial.sudo().write({"state": self.result, "note": self.what if self.result == "change" else False})
        if self.result == "change":
            if self.again:
                self.env["tailor.trial"].sudo().create({"garment_id": garment.id, "date": self.again})
            self.env["tailor.rework"]._open(garment, "trial", self.what, staff=self.staff_id, charge=self.charge)
        garment._refresh()
        return CLOSE


class TailorProblem(models.TransientModel):
    """An alteration, a garment that came back, a mistake or damage: what to do, who pays."""
    _name = "tailor.problem"
    _description = "Alteration or Problem"

    garment_id = fields.Many2one("tailor.garment", required=True, readonly=True)
    company_id = fields.Many2one(related="garment_id.company_id")
    currency_id = fields.Many2one(related="company_id.currency_id")
    ordered = fields.Integer(related="garment_id.quantity", string="Of")
    reason = fields.Selection(REASONS, required=True, compute="_compute_reason", store=True, readonly=False, precompute=True)
    what = fields.Text(string="What to Do", required=True)
    quantity = fields.Integer(string="Pieces", compute="_compute_quantity", store=True, readonly=False, precompute=True)
    stage_ids = fields.Many2many("tailor.stage", string="Steps to Do Again", domain="[('kind', '=', 'work'), ('company_id', '=', company_id)]", compute="_compute_stage_ids", store=True, readonly=False,
                                 help="Empty: one alteration step.")
    staff_id = fields.Many2one("tailor.staff", string="Done By", domain="[('company_id', '=', company_id)]", help="Empty: whoever usually does the step.")
    charge = fields.Monetary(string="Charge the Customer", help="Before tax. 0: free.")
    lost_metres = fields.Float(string="Fabric Lost (Metres)", digits=compat.QTY_DIGITS, help="New fabric needed. It leaves stock, or is taken from the customer's fabric.")
    is_manager = fields.Boolean(compute="_compute_is_manager")
    fault_id = fields.Many2one("tailor.staff", string="Mistake By", domain="[('company_id', '=', company_id)]")
    pay = fields.Selection(PAY, string="Pay for This Work", default="plan", required=True)
    rate = fields.Monetary(string="Rate per Piece")
    deduct = fields.Monetary(string="Take Off Their Pay")

    @api.depends("garment_id")
    def _compute_reason(self):
        for rec in self:
            rec.reason = "return" if rec.garment_id.state == "delivered" else "mistake"

    @api.depends("garment_id")
    def _compute_quantity(self):
        for rec in self:
            rec.quantity = rec.garment_id.quantity

    @api.depends("reason")
    def _compute_stage_ids(self):
        """Damaged pieces start again from the first step."""
        for rec in self:
            rec.stage_ids = rec.garment_id.type_id.stage_ids.filtered("active") if rec.reason == "damage" else False

    @api.depends_context("uid")
    def _compute_is_manager(self):
        self.is_manager = self.env.user.has_group(MANAGER)

    def action_save(self):
        self.ensure_one()
        need(self.env, COUNTER, self.env._("Only the counter records problems."))
        compat.check_access(self.garment_id, "write")
        if (self.pay != "plan" or self.deduct or self.rate) and not self.env.user.has_group(MANAGER):
            raise UserError(self.env._("Only a manager decides about pay for this work."))
        if self.deduct and not self.fault_id:
            raise UserError(self.env._("Choose who made the mistake."))
        self.env["tailor.rework"]._open(self.garment_id, self.reason, self.what, stages=self.stage_ids, staff=self.staff_id, quantity=self.quantity, pay=self.pay, rate=self.rate,
                                        charge=self.charge, lost=self.lost_metres, fault=self.fault_id, deduct=self.deduct)
        return CLOSE


class TailorBulk(models.TransientModel):
    """Add garments for a school, a company or a team: by size, or one person after the other."""
    _name = "tailor.bulk"
    _description = "Add Sizes or People"

    order_id = fields.Many2one("tailor.order", required=True, readonly=True)
    client_id = fields.Many2one(related="order_id.client_id")
    company_id = fields.Many2one(related="order_id.company_id")
    type_ids = fields.Many2many("tailor.garment.type", string="Garments", required=True, domain="[('company_id', '=', company_id)]")
    how = fields.Selection([("size", "By size"), ("people", "Person by person")], string="Add", required=True, default="size")
    size_line_ids = fields.One2many("tailor.bulk.size", "wizard_id", string="Sizes")
    member_ids = fields.Many2many("tailor.client", string="People", domain="[('parent_id', '=', client_id)]")
    names = fields.Text(string="New People", help="One person per line: name, number, class or department, size. Only the name is needed. You can paste from a spreadsheet.")
    quantity = fields.Integer(string="Pieces Each", default=1, required=True)
    fabric_from = fields.Selection([("none", "None"), ("stock", "From Our Shelf")], string="Fabric", required=True, default="none")
    fabric_id = fields.Many2one("product.product", string="Our Fabric", domain="[('type', '!=', 'service')]")

    def _size(self, garment_type, size):
        return self.env["tailor.measure.set"].search([("is_size", "=", True), ("type_id", "=", garment_type.id), ("size", "=ilike", size.strip())], limit=1)

    def action_add(self):
        self.ensure_one()
        order = self.order_id
        rows, start = [], max(order.garment_ids.mapped("sequence"), default=0)
        if self.quantity < 1:
            raise UserError(self.env._("Enter at least one piece."))
        if self.how == "size":
            for line in self.size_line_ids.filtered("quantity"):
                for garment_type in self.type_ids:
                    size = self._size(garment_type, line.size)
                    rows.append({"type_id": garment_type.id, "quantity": line.quantity, "set_id": size.id, "person_id": False, "note": False if size else self.env._("Size %s", line.size)})
        else:
            people = [(member, "") for member in self.member_ids]
            for text in (self.names or "").splitlines():
                parts = [part.strip() for part in text.replace("\t", ",").replace(";", ",").split(",")] + ["", "", ""]
                if not parts[0]:
                    continue
                known = self.env["tailor.client"].search([("parent_id", "=", self.client_id.id), ("name", "=ilike", parts[0]), ("code", "=", parts[1] or False)], limit=1)
                member = known or self.env["tailor.client"].create({
                    "name": parts[0], "code": parts[1] or False, "team": parts[2] or False, "parent_id": self.client_id.id, "company_id": order.company_id.id, "relation": "staff" if not parts[3] else "other"})
                people.append((member, parts[3]))
            for member, size in people:
                for garment_type in self.type_ids:
                    row = {"type_id": garment_type.id, "quantity": self.quantity, "person_id": member.id}
                    chart = self._size(garment_type, size) if size else False
                    if chart:
                        row["set_id"] = chart.id
                    elif size:
                        row["note"] = self.env._("Size %s", size)
                    rows.append(row)
        if not rows:
            raise UserError(self.env._("Add sizes with pieces, or people."))
        for i, row in enumerate(rows, 1):
            row.update(order_id=order.id, sequence=start + i, fabric_from=self.fabric_from, fabric_id=self.fabric_id.id if self.fabric_from == "stock" else False)
        self.env["tailor.garment"].create(rows)
        return CLOSE


class TailorBulkSize(models.TransientModel):
    _name = "tailor.bulk.size"
    _description = "Pieces of a Size"

    wizard_id = fields.Many2one("tailor.bulk", required=True, ondelete="cascade")
    size = fields.Char(required=True)
    quantity = fields.Integer(string="Pieces", required=True)
