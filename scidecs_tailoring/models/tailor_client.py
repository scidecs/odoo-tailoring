# -*- coding: utf-8 -*-
from urllib.parse import quote

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from .tailor_branch import COUNTER

RELATIONS = [("spouse", "Husband or Wife"), ("child", "Child"), ("parent", "Parent"), ("sibling", "Brother or Sister"), ("friend", "Friend"), ("staff", "Employee"),
             ("student", "Student"), ("other", "Other")]


class TailorClient(models.Model):
    """A customer who orders and pays, or someone the customer orders for."""
    _name = "tailor.client"
    _description = "Customer"
    _inherit = ["mail.thread", "mail.activity.mixin", "image.mixin"]
    _order = "name"
    _rec_names_search = ["name", "phone", "code"]
    _check_company_auto = True

    name = fields.Char(required=True, index="trigram", tracking=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    kind = fields.Selection([("person", "Person"), ("company", "Company or School")], string="Type", required=True, default="person")
    parent_id = fields.Many2one("tailor.client", string="Belongs To", check_company=True, index=True, ondelete="restrict", domain="[('parent_id', '=', False), ('id', '!=', id)]",
                                help="The customer who orders and pays: a parent, a school or an employer.")
    member_ids = fields.One2many("tailor.client", "parent_id", string="Family or People")
    relation = fields.Selection(RELATIONS)
    code = fields.Char(string="Employee or Roll No.")
    team = fields.Char(string="Class or Department")
    partner_id = fields.Many2one("res.partner", string="Contact", readonly=True, copy=False, ondelete="restrict", index=True)
    phone = fields.Char(index=True)
    email = fields.Char()
    gender = fields.Selection([("female", "Female"), ("male", "Male"), ("other", "Other")])
    birthday = fields.Date()
    branch_id = fields.Many2one("tailor.branch", string="Usual Shop", check_company=True)
    likes = fields.Text(string="Fit and Style", help="For example: loose fit, left shoulder lower, no side pockets.")
    note = fields.Text(string="Notes")
    pay_later_limit = fields.Monetary(string="May Owe Up To", tracking=True, groups=COUNTER,
                                      help="The counter can hand over garments with this much unpaid. 0: everything is paid at delivery.")
    set_ids = fields.One2many("tailor.measure.set", "client_id", string="Measurements")
    order_ids = fields.One2many("tailor.order", "client_id", string="Orders", groups=COUNTER)
    worn_ids = fields.One2many("tailor.garment", "person_id", string="Garments")
    order_count = fields.Integer(string="Order Count", compute="_compute_orders", groups=COUNTER, compute_sudo=True)
    set_count = fields.Integer(string="Measurement Sets", compute="_compute_set_count")
    owes = fields.Monetary(string="Still to Pay", compute="_compute_orders", groups=COUNTER, compute_sudo=True)
    duplicate_count = fields.Integer(compute="_compute_duplicate_count")
    is_manager = fields.Boolean(compute="_compute_is_manager")

    @api.constrains("parent_id")
    def _check_parent(self):
        for person in self:
            if person.parent_id and (person.parent_id == person or person.parent_id.parent_id or person.member_ids):
                raise ValidationError(self.env._("%s can't belong to this customer: families and companies have one level only.", person.name))
            if person.parent_id and person.sudo().order_ids:
                raise ValidationError(self.env._("%s has orders of their own and can't be moved under another customer.", person.name))

    def write(self, vals):
        if "pay_later_limit" in vals and not self.env.su and not self.env.user.has_group("scidecs_tailoring.group_tailor_manager"):
            raise UserError(self.env._("Only a manager can change how much a customer may owe."))
        res = super().write(vals)
        same = {k: vals[k] for k in ("name", "phone", "email") if k in vals}
        if same:
            self.sudo().partner_id.write(same)
        return res

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and not self.env.user.has_group("scidecs_tailoring.group_tailor_manager"):
            for vals in vals_list:
                vals.pop("pay_later_limit", None)
        return super().create(vals_list)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_used(self):
        for person in self.sudo():
            if person.order_ids or person.worn_ids or person.member_ids:
                raise UserError(self.env._("%s has orders or family members. Archive instead.", person.name))

    def _payer(self):
        self.ensure_one()
        return self.parent_id or self

    def _contact(self):
        """The Odoo contact of the customer who pays, created with the first order."""
        payer = self._payer().sudo()
        if not payer.partner_id:
            payer.partner_id = self.env["res.partner"].sudo().create({
                "name": payer.name, "phone": payer.phone, "email": payer.email, "company_id": payer.company_id.id, "is_company": payer.kind == "company"})
        return payer.partner_id

    @api.depends("name", "parent_id")
    @api.depends_context("show_payer")
    def _compute_display_name(self):
        for person in self:
            person.display_name = "%s (%s)" % (person.name, person.parent_id.name) if person.parent_id and self.env.context.get("show_payer") else person.name

    def _compute_orders(self):
        orders = self.env["tailor.order"].sudo().search([("client_id", "in", self.ids), ("state", "!=", "draft")])
        for person in self:
            mine = orders.filtered(lambda o: o.client_id == person)
            person.order_count = len(mine)
            person.owes = sum(mine.mapped("balance"))

    @api.depends("set_ids")
    def _compute_set_count(self):
        for person in self:
            person.set_count = len(person.set_ids)

    @api.depends("phone")
    def _compute_duplicate_count(self):
        for person in self:
            digits = "".join(c for c in person.phone or "" if c.isdigit())
            person.duplicate_count = self.search_count([
                ("phone", "=", person.phone), ("company_id", "=", person.company_id.id), ("parent_id", "=", False), ("id", "!=", person._origin.id or 0)]) if len(digits) >= 6 and not person.parent_id else 0

    @api.depends_context("uid")
    def _compute_is_manager(self):
        self.is_manager = self.env.user.has_group("scidecs_tailoring.group_tailor_manager")

    def _latest_set(self, garment_type):
        """The newest measurements for this garment, or for one that shares its template."""
        self.ensure_one()
        return self.set_ids.filtered(lambda s: s.type_id == garment_type).sorted(lambda s: (s.date, s.id), reverse=True)[:1]

    # ------------------------------------------------------------------ buttons
    def _open(self, name, model, domain, **context):
        return {"type": "ir.actions.act_window", "name": name, "res_model": model, "view_mode": "list,form", "domain": domain, "context": context}

    def action_new_order(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "name": self.env._("New Order"), "res_model": "tailor.order", "view_mode": "form",
                "context": {"default_client_id": self._payer().id, "default_kind": "bulk" if self._payer().kind == "company" else "tailor"}}

    def action_new_set(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "name": self.env._("New Measurements"), "res_model": "tailor.measure.set", "view_mode": "form", "context": {"default_client_id": self.id}}

    def action_view_orders(self):
        return self._open(self.env._("Orders"), "tailor.order", [("client_id", "=", self._payer().id)], default_client_id=self._payer().id)

    def action_view_sets(self):
        return self._open(self.env._("Measurements"), "tailor.measure.set", [("client_id", "in", (self | self.member_ids).ids)], default_client_id=self.id)

    def action_view_duplicates(self):
        return self._open(self.env._("Same Phone Number"), "tailor.client", [("phone", "=", self.phone)])

    def action_whatsapp(self):
        """Open WhatsApp with this number. Nothing is sent by Odoo."""
        self.ensure_one()
        return self._whatsapp(self.env._("Hello %s,", self.name))

    def _whatsapp(self, text):
        phone = (self.phone or self.parent_id.phone or "").strip()
        digits = "".join(c for c in phone if c.isdigit())
        if len(digits) < 8:
            raise UserError(self.env._("Enter the phone number of %s with its country code first.", self.name))
        if not phone.startswith(("+", "00")) and len(digits) == 10:
            digits = str(self.company_id.country_id.phone_code or "") + digits
        return {"type": "ir.actions.act_url", "target": "new",
                "url": "https://wa.me/%s?text=%s" % (digits[2:] if digits.startswith("00") else digits, quote(text))}
