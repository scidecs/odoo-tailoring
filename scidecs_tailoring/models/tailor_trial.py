# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import UserError

from . import compat

REASONS = [("trial", "Found at the Trial"), ("return", "Came Back After Delivery"), ("mistake", "Mistake Found in the Workshop"), ("damage", "Damaged"), ("change", "Customer Wants a Change")]


class TailorTrial(models.Model):
    _name = "tailor.trial"
    _description = "Trial"
    _order = "date desc, id desc"
    _check_company_auto = True

    garment_id = fields.Many2one("tailor.garment", required=True, ondelete="cascade", index=True, check_company=True, domain="[('state', 'in', ('work', 'ready'))]")
    company_id = fields.Many2one(related="garment_id.company_id", store=True, index=True)
    branch_id = fields.Many2one(related="garment_id.branch_id", store=True)
    order_id = fields.Many2one(related="garment_id.order_id", store=True)
    client_id = fields.Many2one(related="garment_id.client_id", store=True)
    person_id = fields.Many2one(related="garment_id.person_id")
    phone = fields.Char(related="client_id.phone")
    stage_id = fields.Many2one(related="garment_id.stage_id")
    date = fields.Date(required=True, default=lambda self: compat.today(self), index=True)
    state = fields.Selection([("planned", "Planned"), ("ok", "Fits"), ("change", "To Change"), ("skipped", "Skipped")], string="Result", default="planned", required=True, readonly=True, index=True)
    note = fields.Text(string="What to Change")

    @api.depends("garment_id", "date")
    def _compute_display_name(self):
        for trial in self:
            trial.display_name = trial.garment_id.display_name

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                vals.pop("state", None)
        trials = super().create(vals_list)
        if not self.env.su:
            if any(t.garment_id.state not in ("work", "ready") for t in trials):
                raise UserError(self.env._("A trial is for a garment in the workshop."))
            trials.garment_id._refresh()
        return trials

    def write(self, vals):
        if not self.env.su and ("state" in vals or "garment_id" in vals or ("date" in vals and any(t.state != "planned" for t in self))):
            raise UserError(self.env._("Press Trial Result to record how it went."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_planned(self):
        if any(t.state in ("ok", "change") for t in self):
            raise UserError(self.env._("This trial took place and can't be deleted."))

    def unlink(self):
        garments = self.garment_id
        res = super().unlink()
        garments.exists()._refresh()
        return res

    def action_result(self):
        self.ensure_one()
        return self.garment_id._wizard(self.env._("Trial Result"), "tailor.trial.result", trial_id=self.id)

    def action_whatsapp(self):
        self.ensure_one()
        return self.order_id._message(self.branch_id.trial_text, self.garment_id, self.date)


class TailorRework(models.Model):
    """Something that has to be changed or made again, why, and who pays for it."""
    _name = "tailor.rework"
    _description = "Alteration or Problem"
    _order = "date desc, id desc"
    _check_company_auto = True

    garment_id = fields.Many2one("tailor.garment", required=True, readonly=True, ondelete="cascade", index=True, check_company=True)
    company_id = fields.Many2one(related="garment_id.company_id", store=True, index=True)
    branch_id = fields.Many2one(related="garment_id.branch_id", store=True)
    order_id = fields.Many2one(related="garment_id.order_id", store=True)
    client_id = fields.Many2one(related="garment_id.client_id", store=True)
    type_id = fields.Many2one(related="garment_id.type_id", string="Garment Type", store=True)
    date = fields.Date(required=True, readonly=True, default=lambda self: compat.today(self))
    reason = fields.Selection(REASONS, required=True, readonly=True)
    what = fields.Text(string="What to Do", required=True)
    line_id = fields.Many2one("tailor.order.line", string="Charge", readonly=True, ondelete="set null")
    charged = fields.Boolean(compute="_compute_charged", store=True)
    fault_id = fields.Many2one("tailor.staff", string="Mistake By", readonly=True, check_company=True, ondelete="restrict")
    lost_metres = fields.Float(string="Fabric Lost", readonly=True, digits=compat.QTY_DIGITS)
    task_ids = fields.One2many("tailor.task", "rework_id", string="Steps", readonly=True)

    @api.depends("line_id")
    def _compute_charged(self):
        for rec in self:
            rec.charged = bool(rec.line_id)

    @api.depends("reason", "garment_id")
    def _compute_display_name(self):
        labels = dict(self._fields["reason"]._description_selection(self.env))
        for rec in self:
            rec.display_name = "%s, %s" % (rec.garment_id.code or "", labels.get(rec.reason, ""))

    @api.model
    def _open(self, garment, reason, what, stages=None, staff=None, quantity=0, pay="plan", rate=0.0, charge=0.0, taxes=None, lost=0.0, fault=None, deduct=0.0):
        """Note the problem, open the steps to do again, and book what it costs."""
        g, branch = garment.sudo(), garment.branch_id.sudo()
        if g.state not in ("work", "ready", "delivered"):
            raise UserError(self.env._("%s was cancelled or taken back.", garment.display_name))
        if not what:
            raise UserError(self.env._("Write what has to be changed."))
        if charge < 0 or deduct < 0 or lost < 0 or rate < 0:
            raise UserError(self.env._("Amounts and metres can't be negative."))
        pieces = quantity or g.quantity
        if not 0 < pieces <= g.quantity:
            raise UserError(self.env._("Choose between 1 and %s pieces.", g.quantity))
        if g.state == "delivered":
            if pieces < g.quantity:
                g = g._split_delivered(pieces)
            g.write({"state": "work", "came_back": True, "delivered_date": False})
            g.order_id._refresh_state()
        rec = self.sudo().create({"garment_id": g.id, "reason": reason, "what": what, "fault_id": fault.id if fault else False, "lost_metres": lost})
        altering = not stages
        stages = stages or self.env["tailor.stage"]._special("alteration", g.company_id)
        self.env["tailor.task"].sudo().create([{
            "garment_id": g.id, "stage_id": stage.id, "quantity": pieces, "kind": "alteration" if altering else "redo", "rework_id": rec.id, "pay": pay, "rate": rate,
            "staff_id": (staff if staff and (len(stages) == 1 or not staff.stage_ids or stage in staff.stage_ids) else stage.sudo().staff_id).id} for stage in stages])
        if charge:
            rec.line_id = self.env["tailor.order.line"].sudo().create({
                "order_id": g.order_id.id, "kind": "alteration", "garment_id": g.id, "name": what.splitlines()[0][:100], "quantity": 1, "price_unit": charge,
                "tax_ids": [(6, 0, (taxes if taxes is not None else branch.charge_tax_ids).ids)]})
        if lost:
            # The new pieces need fabric again; what was cut before stays used.
            if g.fabric_taken:
                g.fabric_used += lost
                g._move_fabric(lost)
            else:
                g.fabric_used = (g.fabric_used or g.fabric_planned) + lost
        if deduct and fault:
            self.env["tailor.earning"]._deduct(fault, g, deduct, what)
        g._refresh()
        return rec
