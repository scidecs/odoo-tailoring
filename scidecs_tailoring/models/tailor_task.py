# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from . import compat
from .tailor_branch import COUNTER, MANAGER, need

PAY = [("plan", "By Pay Plan"), ("rate", "Own Rate"), ("none", "No Pay")]


class TailorTask(models.Model):
    """One step on a garment: who does it, how many pieces, and what it pays."""
    _name = "tailor.task"
    _description = "Workshop Step"
    _order = "garment_id, sequence, id"
    _check_company_auto = True

    garment_id = fields.Many2one("tailor.garment", required=True, readonly=True, ondelete="cascade", index=True, check_company=True)
    order_id = fields.Many2one(related="garment_id.order_id", store=True, index=True)
    company_id = fields.Many2one(related="garment_id.company_id", store=True, index=True)
    branch_id = fields.Many2one(related="garment_id.branch_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    type_id = fields.Many2one(related="garment_id.type_id", string="Garment Type", store=True, index=True)
    person_id = fields.Many2one(related="garment_id.person_id")
    promised_date = fields.Date(related="garment_id.promised_date", store=True)
    urgent = fields.Boolean(related="garment_id.urgent")
    garment_state = fields.Selection(related="garment_id.state", string="Garment Status", store=True)
    stage_id = fields.Many2one("tailor.stage", string="Step", required=True, check_company=True, ondelete="restrict", index=True, domain="[('kind', 'in', ('work', 'alteration'))]")
    sequence = fields.Integer(related="stage_id.sequence", store=True)
    kind = fields.Selection([("normal", "Making"), ("alteration", "Alteration"), ("redo", "Done Again")], string="Type", default="normal", required=True, readonly=True)
    rework_id = fields.Many2one("tailor.rework", string="Because Of", readonly=True, ondelete="set null", index=True)
    todo = fields.Text(string="What to Do", related="rework_id.what")
    quantity = fields.Integer(string="Pieces", required=True, default=1)
    staff_id = fields.Many2one("tailor.staff", string="Done By", check_company=True, index=True, ondelete="restrict")
    state = fields.Selection([("todo", "Open"), ("doing", "Working"), ("done", "Done")], string="Status", default="todo", required=True, readonly=True, index=True)
    given_date = fields.Date(string="Given On", readonly=True)
    due_date = fields.Date(string="Due")
    done_date = fields.Date(string="Done On", readonly=True, index=True)
    jobwork_id = fields.Many2one("tailor.jobwork", string="Sent-Out Slip", readonly=True, ondelete="set null", index=True)
    late = fields.Boolean(compute="_compute_late")
    turn = fields.Boolean(string="Ready to Start", compute="_compute_turn", help="Everything before this step is done.")
    mine = fields.Boolean(compute="_compute_turn")

    # Pay
    pay = fields.Selection(PAY, string="Pays", default="plan", required=True, groups=MANAGER)
    rate = fields.Monetary(string="Rate per Piece", groups=MANAGER)
    earning_ids = fields.One2many("tailor.earning", "task_id", groups=MANAGER)
    earned = fields.Monetary(compute="_compute_earned", groups=MANAGER)

    compat.sql_constraints(locals(), ("positive", "CHECK(quantity > 0)", "Pieces must be above zero."))

    @api.depends("earning_ids.amount")
    def _compute_earned(self):
        for task in self:
            task.earned = sum(task.earning_ids.mapped("amount"))

    @api.depends("due_date", "promised_date", "state", "garment_state")
    def _compute_late(self):
        for task in self:
            day = task.due_date or task.promised_date
            task.late = bool(task.state != "done" and task.garment_state in ("work", "ready") and day and day < (task.branch_id or self.env["tailor.branch"])._today())

    @api.depends("garment_id.task_ids.state", "staff_id")
    @api.depends_context("uid")
    def _compute_turn(self):
        for task in self:
            task.turn = task.state != "done" and task.stage_id == task.garment_id.stage_id
            task.mine = task.staff_id.user_id == self.env.user

    @api.depends("garment_id", "stage_id")
    def _compute_display_name(self):
        for task in self:
            task.display_name = "%s, %s" % (task.stage_id.name or "", task.garment_id.display_name or "")

    @api.constrains("staff_id", "stage_id")
    def _check_staff(self):
        for task in self.filtered("staff_id"):
            if task.staff_id.stage_ids and task.stage_id not in task.staff_id.stage_ids:
                raise ValidationError(self.env._("%(staff)s does not do %(stage)s. Change it under Team.", staff=task.staff_id.name, stage=task.stage_id.name))

    @api.constrains("quantity", "stage_id", "garment_id")
    def _check_pieces(self):
        for task in self.filtered(lambda t: t.kind == "normal"):
            if sum(task.garment_id.task_ids.filtered(lambda t: t.stage_id == task.stage_id and t.kind == "normal").mapped("quantity")) > task.garment_id.quantity:
                raise ValidationError(self.env._("%(stage)s is planned for more pieces than %(garment)s has.", stage=task.stage_id.name, garment=task.garment_id.display_name))

    # ------------------------------------------------------------------ rights
    OWN = {"state", "given_date", "done_date", "jobwork_id", "garment_id", "kind", "rework_id"}

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                for key in self.OWN - {"garment_id"}:
                    vals.pop(key, None)
        tasks = super().create(vals_list)
        if not self.env.su:
            if any(g.state not in ("draft", "work", "ready") for g in tasks.garment_id):
                raise UserError(self.env._("This garment is not in the workshop."))
            tasks.garment_id._refresh()
        return tasks

    def write(self, vals):
        if not self.env.su:
            if self.OWN & set(vals):
                raise AccessError(self.env._("Use the buttons on the step."))
            if {"staff_id", "stage_id", "quantity", "pay", "rate"} & set(vals) and any(t.state == "done" for t in self):
                raise UserError(self.env._("This step is done. Open it again first."))
        res = super().write(vals)
        if {"stage_id", "quantity"} & set(vals) and not self.env.su:
            self.garment_id._refresh()
        return res

    def unlink(self):
        if self.env.context.get("tailor_quiet"):
            return super().unlink()
        if any(t.state == "done" for t in self):
            raise UserError(self.env._("This step is done. Open it again first."))
        garments = self.garment_id
        res = super().unlink()
        garments.exists()._refresh()
        return res

    def _split(self, pieces):
        """Cut a step in two, with its pay. Returns the part of ``pieces``."""
        self.ensure_one()
        task = self.sudo()
        if not 0 < pieces < task.quantity:
            raise UserError(self.env._("Choose between 1 and %s pieces.", task.quantity - 1))
        share = pieces / task.quantity
        task.quantity -= pieces
        new = task.copy({"quantity": pieces, "state": task.state, "given_date": task.given_date, "done_date": task.done_date, "jobwork_id": task.jobwork_id.id, "rework_id": task.rework_id.id})
        for earning in task.earning_ids:
            part = task.currency_id.round(earning.amount * share)
            earning.copy({"task_id": new.id, "quantity": earning.quantity * share, "amount": part, "statement_id": earning.statement_id.id})
            earning.write({"quantity": earning.quantity * (1 - share), "amount": earning.amount - part})
        return new

    def _may_work(self):
        """Tailors press the buttons on their own work; the counter on all."""
        if self.env.su or self.env.user.has_group(COUNTER):
            compat.check_access(self, "write")
        elif any(t.staff_id.user_id != self.env.user for t in self):
            raise AccessError(self.env._("This work was given to someone else."))

    # ------------------------------------------------------------------ buttons
    def action_start(self):
        self._may_work()
        for task in self.sudo():
            if task.state != "todo" or task.garment_id.state not in ("work", "ready"):
                raise UserError(self.env._("This step was already started, or the garment left the workshop."))
            task.write({"state": "doing", "given_date": task.given_date or task.branch_id._today()})

    def action_done(self):
        """Finish the step. For cutting, ask how much fabric was used."""
        self._may_work()
        if any(t.state == "done" for t in self):
            raise UserError(self.env._("This step is already done."))
        if any(t.garment_id.state not in ("work", "ready") for t in self):
            raise UserError(self.env._("The garment left the workshop."))
        if len(self) == 1 and self.sudo()._asks_metres() and not self.env.context.get("tailor_metres_known"):
            return {"type": "ir.actions.act_window", "name": self.env._("Fabric Used"), "res_model": "tailor.cut", "view_mode": "form", "target": "new", "context": {"default_task_id": self.id}}
        self.sudo()._finish()
        self.sudo().garment_id._refresh()
        return True

    def _asks_metres(self):
        g = self.garment_id
        others = g.task_ids.filtered(lambda t: t.stage_id.takes_fabric and t.state != "done") - self
        return self.stage_id.takes_fabric and g.fabric_from != "none" and not g.fabric_taken and not others

    def action_reopen(self):
        need(self.env, COUNTER, self.env._("Ask the counter to open this step again."))
        compat.check_access(self, "write")
        if any(t.state != "done" or t.garment_id.state not in ("work", "ready") for t in self):
            raise UserError(self.env._("Only a finished step of a garment in the workshop can be opened again."))
        self.sudo()._reopen()
        self.sudo().garment_id._refresh()

    def action_open_garment(self):
        return self.garment_id.action_open()

    def _finish(self):
        for task in self.sudo().filtered(lambda t: t.state != "done"):
            task.write({"state": "done", "done_date": task.branch_id._today()})
            self.env["tailor.earning"]._from_task(task)

    def _reopen(self):
        for task in self.sudo():
            task.earning_ids._take_back()
            task.write({"state": "todo", "done_date": False})


class TailorJobwork(models.Model):
    """Garments sent to someone outside, such as an embroiderer, with a date to come back."""
    _name = "tailor.jobwork"
    _description = "Work Sent Out"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date desc, id desc"
    _check_company_auto = True

    name = fields.Char(string="Slip No.", readonly=True, copy=False, default="New")
    staff_id = fields.Many2one("tailor.staff", string="Sent To", required=True, readonly=True, check_company=True, ondelete="restrict", index=True)
    phone = fields.Char(related="staff_id.phone")
    branch_id = fields.Many2one("tailor.branch", string="Shop", required=True, readonly=True, check_company=True)
    company_id = fields.Many2one(related="branch_id.company_id", store=True, index=True)
    date = fields.Date(string="Sent On", required=True, readonly=True)
    due_date = fields.Date(string="Back By", tracking=True)
    note = fields.Text(string="Instructions")
    task_ids = fields.One2many("tailor.task", "jobwork_id", string="Garments", readonly=True)
    piece_count = fields.Integer(string="Pieces", compute="_compute_state", store=True)
    back_count = fields.Integer(string="Came Back", compute="_compute_state", store=True)
    state = fields.Selection([("out", "Out"), ("part", "Partly Back"), ("back", "Back")], string="Status", compute="_compute_state", store=True)
    late = fields.Boolean(compute="_compute_late")

    @api.depends("task_ids.state", "task_ids.quantity")
    def _compute_state(self):
        for rec in self:
            rec.piece_count = sum(rec.task_ids.mapped("quantity"))
            rec.back_count = sum(rec.task_ids.filtered(lambda t: t.state == "done").mapped("quantity"))
            rec.state = "back" if rec.back_count >= rec.piece_count else "part" if rec.back_count else "out"

    @api.depends("due_date", "state")
    def _compute_late(self):
        for rec in self:
            rec.late = bool(rec.state != "back" and rec.due_date and rec.due_date < rec.branch_id._today())

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals["name"] = self.env["ir.sequence"].next_by_code("tailor.jobwork") or "New"
        return super().create(vals_list)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_empty(self):
        if any(rec.task_ids for rec in self):
            raise UserError(self.env._("Garments are on this slip, so it can't be deleted."))

    def action_all_back(self):
        for rec in self:
            rec.task_ids.filtered(lambda t: t.state != "done").with_context(tailor_metres_known=True).action_done()

    def action_print(self):
        return self.env.ref("scidecs_tailoring.report_jobwork").report_action(self)
