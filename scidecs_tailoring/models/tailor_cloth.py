# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from . import compat


class TailorCloth(models.Model):
    """Fabric that belongs to the customer: received, measured, used and what is left given back."""
    _name = "tailor.cloth"
    _description = "Customer's Fabric"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date desc, id desc"
    _check_company_auto = True

    name = fields.Char(string="Fabric No.", readonly=True, copy=False, default="New", index=True)
    client_id = fields.Many2one("tailor.client", string="Customer", required=True, check_company=True, index=True, ondelete="restrict", domain="[('parent_id', '=', False)]")
    company_id = fields.Many2one(related="client_id.company_id", store=True, index=True)
    date = fields.Date(string="Received", required=True, default=lambda self: compat.today(self))
    description = fields.Char(required=True, help="For example navy wool, striped.")
    image_1920 = fields.Image(string="Photo", max_width=1920, max_height=1920)
    said = fields.Float(string="Customer Said", digits=compat.QTY_DIGITS, help="Metres the customer says it is.")
    metres = fields.Float(string="Measured", required=True, digits=compat.QTY_DIGITS, tracking=True)
    faults = fields.Char(string="Faults Seen", help="Stains, holes or shading, noted when the fabric was received.")
    shelf = fields.Char(string="Kept At")
    garment_ids = fields.One2many("tailor.garment", "cloth_id", string="Garments")
    planned = fields.Float(compute="_compute_left", compute_sudo=True, digits=compat.QTY_DIGITS)
    used = fields.Float(compute="_compute_left", compute_sudo=True, digits=compat.QTY_DIGITS)
    returned = fields.Float(string="Given Back", readonly=True, copy=False, digits=compat.QTY_DIGITS, tracking=True)
    returned_on = fields.Date(readonly=True, copy=False)
    left = fields.Float(string="Left", compute="_compute_left", compute_sudo=True, digits=compat.QTY_DIGITS, help="Measured, less what was cut or is planned, less what was given back.")

    compat.sql_constraints(locals(), ("positive", "CHECK(metres > 0 AND said >= 0)", "Measure the fabric first: the metres must be above zero."))

    @api.depends("name", "description", "metres")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = "%s, %s" % (rec.name, rec.description or "")

    @api.depends("metres", "returned", "garment_ids.fabric_planned", "garment_ids.fabric_used", "garment_ids.fabric_taken", "garment_ids.state")
    def _compute_left(self):
        for rec in self:
            taken = rec.garment_ids.filtered("fabric_taken")
            rec.used = sum(taken.mapped("fabric_used"))
            rec.planned = sum((rec.garment_ids - taken).filtered(lambda g: g.state != "cancelled").mapped("fabric_planned"))
            rec.left = rec.metres - rec.used - rec.planned - rec.returned

    @api.constrains("metres")
    def _check_metres(self):
        for rec in self:
            if rec.metres + 0.0001 < rec.used + rec.returned:
                raise ValidationError(self.env._("More of this fabric was already used or given back."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not self.env.su:
                vals.pop("returned", None)
            if vals.get("name", "New") == "New":
                vals["name"] = self.env["ir.sequence"].next_by_code("tailor.cloth") or "New"
        return super().create(vals_list)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_used(self):
        if any(rec.sudo().garment_ids for rec in self):
            raise UserError(self.env._("A garment uses this fabric, so it can't be deleted."))

    def action_return(self):
        """Give the rest back to the customer."""
        for rec in self:
            compat.check_access(rec, "write")
            if rec.left <= 0.0001:
                raise UserError(self.env._("Nothing of %s is left.", rec.name))
            left = rec.left
            rec.sudo().write({"returned": rec.returned + left, "returned_on": compat.today(self)})
            rec.message_post(body=self.env._("%s m given back to the customer.", "%g" % round(left, 3)))
