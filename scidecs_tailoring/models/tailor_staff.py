# -*- coding: utf-8 -*-
from odoo import _
from odoo import api, fields, models
from odoo.exceptions import ValidationError

from . import compat
from .tailor_branch import MANAGER

ROLES = [("master", "Master"), ("cutter", "Cutter"), ("tailor", "Tailor"), ("embroiderer", "Embroiderer"), ("finisher", "Finisher"), ("helper", "Helper"), ("sales", "Counter")]


class TailorStaff(models.Model):
    """Someone who works on garments or takes orders, in the shop or as a job worker outside."""
    _name = "tailor.staff"
    _description = "Tailor or Job Worker"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "sequence, name"
    _check_company_auto = True

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    branch_id = fields.Many2one("tailor.branch", string="Shop", required=True, check_company=True, default=lambda self: self.env["tailor.branch"]._get())
    user_id = fields.Many2one("res.users", string="Odoo User", help="Lets this person see their own work and earnings.")
    role = fields.Selection(ROLES, required=True, default="tailor")
    outside = fields.Boolean(string="Works Outside", help="A job worker who takes garments away. Giving work prints a slip and asks for a date.")
    stage_ids = fields.Many2many("tailor.stage", string="Does", check_company=True, domain="[('kind', 'in', ('work', 'alteration'))]", help="Empty: any work.")
    phone = fields.Char()
    address = fields.Text()
    note = fields.Text()
    open_count = fields.Integer(string="Pieces Now", compute="_compute_open_count")

    # Pay, for managers only
    plan_id = fields.Many2one("tailor.pay.plan", string="Pay Plan", groups=MANAGER, check_company=True, tracking=True)
    salary = fields.Monetary(string="Monthly Salary", groups=MANAGER, tracking=True)
    partner_id = fields.Many2one("res.partner", string="Paid To", groups=MANAGER, ondelete="restrict",
                                 help="Contact used in accounting for pay and advances. Created when first needed.")
    date_joined = fields.Date(groups=MANAGER)
    date_left = fields.Date(groups=MANAGER)

    compat.sql_constraints(locals(), ("user_uniq", "unique(user_id, company_id)", "This Odoo user already belongs to another person."))

    @api.constrains("salary")
    def _check_salary(self):
        if any(person.sudo().salary < 0 for person in self):
            raise ValidationError(_("A salary can't be negative."))

    def _compute_open_count(self):
        tasks = self.env["tailor.task"].sudo().search([("staff_id", "in", self.ids), ("state", "!=", "done"), ("garment_id.state", "in", ("work", "ready"))])
        for person in self:
            person.open_count = sum(tasks.filtered(lambda t: t.staff_id == person).mapped("quantity"))

    def _pay_partner(self):
        self.ensure_one()
        person = self.sudo()
        if not person.partner_id:
            person.partner_id = self.env["res.partner"].sudo().create({"name": person.name, "phone": person.phone, "company_id": person.company_id.id})
        return person.partner_id

    def action_view_work(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "name": self.name, "res_model": "tailor.task", "view_mode": "tree,form",
                "domain": [("staff_id", "=", self.id)], "context": {"search_default_open": 1}}
