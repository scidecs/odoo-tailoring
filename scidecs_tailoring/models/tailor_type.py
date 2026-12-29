# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from . import compat
from .tailor_branch import COUNTER, MANAGER

GENDERS = [("men", "Men"), ("women", "Women"), ("boys", "Boys"), ("girls", "Girls"), ("all", "Everyone")]


class TailorGarmentType(models.Model):
    """What the shop makes: its price, measurements, designs, steps, fabric and trims."""
    _name = "tailor.garment.type"
    _description = "Garment Type"
    _order = "sequence, name"
    _check_company_auto = True

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    image_128 = fields.Image(max_width=256, max_height=256)
    for_who = fields.Selection(GENDERS, string="For", default="all", required=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    price = fields.Monetary(string="Making Price", required=True, groups=COUNTER)
    tax_ids = fields.Many2many("account.tax", string="Taxes", check_company=True, default=lambda self: self.env.company.sudo().account_sale_tax_id,
                               domain="[('type_tax_use', '=', 'sale'), ('company_id', '=', company_id)]")
    product_id = fields.Many2one("product.product", string="Product", readonly=True, copy=False, ondelete="restrict",
                                 help="Billed on invoices. Set the income account and the HSN or SAC code there.")
    stage_ids = fields.Many2many("tailor.stage", string="Steps", check_company=True, domain="[('kind', '=', 'work')]",
                                 default=lambda self: self._default_stages(), help="Work steps of this garment. You can change them on a single garment too.")
    needs_trial = fields.Boolean(string="With a Trial")
    measure_ids = fields.One2many("tailor.type.measure", "type_id", string="Measurements", copy=True)
    group_ids = fields.One2many("tailor.choice.group", "type_id", string="Designs", copy=True)
    fabric_metres = fields.Float(string="Fabric Needed", digits=compat.QTY_DIGITS, help="For one piece, in the unit of the fabric, usually metres.")
    fabric_included = fields.Boolean(string="Fabric Included in Price", help="Fabric from your shelf is not billed on its own.")
    trim_ids = fields.One2many("tailor.type.trim", "type_id", string="Trims", copy=True)
    size_ids = fields.One2many("tailor.measure.set", "type_id", string="Standard Sizes", domain=[("is_size", "=", True)])
    note = fields.Text(string="Notes for the Workshop")

    @api.model
    def _default_stages(self):
        self.env["tailor.stage"]._setup(self.env.company)
        return self.env["tailor.stage"].search([("company_id", "=", self.env.company.id), ("kind", "=", "work"), ("optional", "=", False)])

    @api.constrains("price", "fabric_metres")
    def _check_numbers(self):
        for rec in self:
            if rec.price < 0 or rec.fabric_metres < 0:
                raise ValidationError(self.env._("Price and fabric of %s can't be negative.", rec.name))

    @api.constrains("stage_ids")
    def _check_stages(self):
        for rec in self:
            if not rec.stage_ids:
                raise ValidationError(self.env._("%s needs at least one step.", rec.name))

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._sync_product()
        return records

    def write(self, vals):
        res = super().write(vals)
        if {"name", "price", "tax_ids", "active", "company_id"} & set(vals):
            self._sync_product()
        return res

    def copy_data(self, default=None):
        return [dict(vals, name=self.env._("%s (copy)", rec.name)) if not (default or {}).get("name") else vals
                for rec, vals in zip(self, super().copy_data(default))]

    @api.ondelete(at_uninstall=False)
    def _unlink_except_used(self):
        if self.env["tailor.garment"].sudo().search_count([("type_id", "in", self.ids)], limit=1):
            raise UserError(self.env._("Garments of this type were ordered. Archive it instead."))

    def _sync_product(self):
        # Shop managers need no product rights: the product mirrors a record they may change.
        for rec in self.sudo():
            vals = {"name": rec.name, "list_price": rec.price, "taxes_id": [(6, 0, rec.tax_ids.ids)], "active": rec.active}
            if rec.product_id:
                rec.product_id.with_company(rec.company_id).write(vals)
            else:
                rec.product_id = self.env["product.product"].sudo().with_company(rec.company_id).create(dict(
                    vals, type="service", sale_ok=True, purchase_ok=False, company_id=rec.company_id.id))

    def action_open_product(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "name": self.product_id.name, "res_model": "product.product", "view_mode": "form", "res_id": self.product_id.id}

    @api.model
    def _load_starter(self):
        """Common garments with measurements, designs and steps. Prices are left at zero for the owner."""
        from .starter import DESIGNS, GARMENTS, MEASURES
        company = self.env.company
        self.env["tailor.branch"]._get(company)
        Field = self.env["tailor.measure.field"]
        known = {f.name: f for f in Field.search([("company_id", "=", company.id)])}
        for i, (name, hint) in enumerate(MEASURES):
            if name not in known:
                known[name] = Field.create({"name": name, "hint": hint, "sequence": (i + 1) * 10})
        stages = self.env["tailor.stage"].search([("company_id", "=", company.id), ("kind", "=", "work")])
        plain = stages.filtered(lambda s: not s.optional)
        done = self.browse()
        for i, (name, who, measures, designs, metres, trial, embroidery) in enumerate(GARMENTS):
            if self.with_context(active_test=False).search_count([("name", "=", name), ("company_id", "=", company.id)]):
                continue
            done |= self.create({
                "name": name, "for_who": who, "price": 0, "sequence": (i + 1) * 10, "fabric_metres": metres, "needs_trial": trial,
                "stage_ids": [(6, 0, (stages if embroidery else plain).ids)],
                "measure_ids": [(0, 0, {"field_id": known[m].id, "sequence": (n + 1) * 10, "required": n < 4}) for n, m in enumerate(measures)],
                "group_ids": [(0, 0, {"name": group, "sequence": (n + 1) * 10, "choice_ids": [
                    (0, 0, {"name": choice, "sequence": (c + 1) * 10}) for c, choice in enumerate(DESIGNS[group])]}) for n, group in enumerate(designs)]})
        return done


class TailorTypeTrim(models.Model):
    _name = "tailor.type.trim"
    _description = "Trim of a Garment Type"
    _order = "type_id, id"

    type_id = fields.Many2one("tailor.garment.type", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="type_id.company_id", store=True, index=True)
    product_id = fields.Many2one("product.product", string="Trim", required=True, ondelete="restrict", domain="[('type', '!=', 'service')]")
    uom_id = fields.Many2one(related="product_id.uom_id", string="Unit")
    quantity = fields.Float(string="For One Piece", default=1.0, required=True, digits=compat.QTY_DIGITS)

    compat.sql_constraints(locals(), ("positive", "CHECK(quantity > 0)", "The quantity must be above zero."))


class TailorChoiceGroup(models.Model):
    """A design question on a garment, such as collar or lining."""
    _name = "tailor.choice.group"
    _description = "Design"
    _order = "type_id, sequence, id"

    name = fields.Char(string="Design", required=True)
    type_id = fields.Many2one("tailor.garment.type", string="Garment", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="type_id.company_id", store=True, index=True)
    sequence = fields.Integer(default=10)
    choice_ids = fields.One2many("tailor.choice", "group_id", string="Choices", copy=True)


class TailorChoice(models.Model):
    _name = "tailor.choice"
    _description = "Design Choice"
    _order = "group_id, sequence, id"

    name = fields.Char(required=True)
    group_id = fields.Many2one("tailor.choice.group", string="Design", required=True, ondelete="cascade", index=True)
    type_id = fields.Many2one(related="group_id.type_id", store=True, index=True)
    company_id = fields.Many2one(related="group_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    price = fields.Monetary(string="Extra Price", groups=COUNTER)
    image_128 = fields.Image(string="Sketch", max_width=256, max_height=256)

    compat.sql_constraints(locals(), ("positive", "CHECK(price >= 0)", "An extra price can't be negative."))
