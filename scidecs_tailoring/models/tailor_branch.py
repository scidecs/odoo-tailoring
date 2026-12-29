# -*- coding: utf-8 -*-
import pytz

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from . import compat

STAFF = "scidecs_tailoring.group_tailor_staff"
COUNTER = "scidecs_tailoring.group_tailor_counter"
MANAGER = "scidecs_tailoring.group_tailor_manager"
UNITS = [("in", "Inches"), ("cm", "Centimetres")]
STAGE_KINDS = [("work", "Work"), ("trial", "Trial"), ("alteration", "Alteration"), ("ready", "Ready"), ("delivered", "Delivered")]


def need(env, group, message):
    if not env.su and not env.user.has_group(group):
        raise AccessError(message)


class TailorBranch(models.Model):
    """One shop, with its stock, house rules and pay accounts."""
    _name = "tailor.branch"
    _description = "Shop"
    _order = "sequence, id"
    _check_company_auto = True

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    phone = fields.Char()
    tz = fields.Selection(lambda self: [(tz, tz) for tz in pytz.common_timezones], string="Time Zone", required=True,
                          default=lambda self: self.env.user.tz or "UTC")
    unit = fields.Selection(UNITS, string="Measure In", required=True, default="in")
    location_id = fields.Many2one("stock.location", string="Stock Taken From", check_company=True,
                                  domain="[('usage', '=', 'internal'), ('company_id', '=', company_id)]",
                                  help="Fabric, trims and products sold leave this location.")

    # House rules
    delivery_days = fields.Integer(string="Usual Days to Delivery", default=10)
    trial_days = fields.Integer(string="Trial Days Before Delivery", default=4)
    advance_percent = fields.Float(string="Usual Advance (%)", default=50.0, help="Suggested when an order is taken, and printed on the slip.")
    urgent_percent = fields.Float(string="Extra for Urgent Orders (%)", default=25.0)
    discount_limit = fields.Float(string="Discount the Counter May Give (%)", default=10.0)
    charge_tax_ids = fields.Many2many("account.tax", "tailor_branch_charge_tax_rel", string="Taxes on Alterations and Charges", check_company=True,
                                      domain="[('type_tax_use', '=', 'sale'), ('company_id', '=', company_id)]")
    terms = fields.Text(string="Terms on the Order Slip", default=lambda self: self.env._(
        "Please bring this slip for trial and delivery. Tell us about changes at the trial."))
    trial_text = fields.Text(string="Message for a Trial", required=True, default=lambda self: self.env._(
        "Hello {name}, your {garment} is ready for trial at {shop}. Date: {date}. Order {order}."))
    ready_text = fields.Text(string="Message When Ready", required=True, default=lambda self: self.env._(
        "Hello {name}, {garment} from order {order} is ready at {shop}. Still to pay: {balance}."))

    # Staff pay
    pay_journal_id = fields.Many2one("account.journal", string="Pay Journal", check_company=True,
                                     domain="[('type', '=', 'general'), ('company_id', '=', company_id)]")
    pay_account_id = fields.Many2one("account.account", string="Staff Cost Account",
                                     domain="[('account_type', 'in', ('expense', 'expense_direct_cost'))]")

    @api.constrains("advance_percent", "urgent_percent", "discount_limit", "delivery_days", "trial_days")
    def _check_rules(self):
        for branch in self:
            if any(not 0 <= value <= 100 for value in (branch.advance_percent, branch.discount_limit)) or branch.urgent_percent < 0:
                raise ValidationError(self.env._("Percentages go from 0 to 100."))
            if branch.delivery_days < 0 or branch.trial_days < 0:
                raise ValidationError(self.env._("Days can't be negative."))

    # ------------------------------------------------------------------ set-up
    @api.model
    def _setup_all(self):
        """Every company starts with one shop and the usual stages, so the first screen works right after installing."""
        for company in self.env["res.company"].sudo().search([]):
            self._get(company)

    @api.model
    def _get(self, company=None):
        company = company or self.env.company
        branch = self.search([("company_id", "=", company.id)], limit=1)
        if not branch:
            tz = company.partner_id.tz or self.env.user.tz
            branch = self.sudo().create({"name": company.name, "company_id": company.id,
                                         "tz": tz if tz in pytz.all_timezones_set else "UTC"}).with_env(self.env)
        self.env["tailor.stage"]._setup(company)
        return branch

    def _stock_location(self):
        self.ensure_one()
        location = self.sudo().location_id or self.env["stock.warehouse"].sudo().search(
            [("company_id", "=", self.company_id.id)], limit=1).lot_stock_id
        if not location:
            raise UserError(self.env._("Choose the stock location of %s in Settings, Shops.", self.name))
        return location

    # ------------------------------------------------------------------ time
    @api.model
    def _now(self):
        return fields.Datetime.now()

    def _today(self):
        zone = pytz.timezone(self.tz or "UTC") if self else pytz.utc
        return pytz.utc.localize(self._now()).astimezone(zone).date()

    # ------------------------------------------------------------------ stock
    def _stock_out(self, items, origin, usage="production", back=False):
        """Take products from the shop: used in a garment, or sold to a customer. ``back`` returns them."""
        self.ensure_one()
        items = [(product, quantity) for product, quantity in items if product and compat.is_stocked(product) and quantity > 0]
        if not items:
            return self.env["stock.move"].sudo()
        source = self._stock_location()
        Location = self.env["stock.location"].sudo()
        company = [("company_id", "in", (self.company_id.id, False))]
        target = Location.search([("usage", "=", usage)] + company, limit=1) or Location.search([("usage", "=", "inventory")] + company, limit=1)
        if back:
            source, target = target, source
        Move = self.env["stock.move"].sudo().with_company(self.company_id)
        moves = Move
        for product, quantity in items:
            vals = {"product_id": product.id, "product_uom_qty": quantity, compat.move_uom_field(self.env): product.uom_id.id,
                    "location_id": source.id, "location_dest_id": target.id, "company_id": self.company_id.id, "origin": origin}
            if compat.has_field(self.env, "stock.move", "name"):
                vals["name"] = origin
            moves |= Move.create(vals)
        moves._action_confirm(merge=False)
        moves._action_assign()
        for move in moves:
            move.quantity = move.product_uom_qty
            move.picked = True
        moves._action_done()
        return moves


class TailorStage(models.Model):
    """A place in the workshop. The owner names them and puts them in order."""
    _name = "tailor.stage"
    _description = "Workshop Stage"
    _order = "sequence, id"
    _check_company_auto = True

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    kind = fields.Selection(STAGE_KINDS, string="Type", required=True, default="work")
    takes_fabric = fields.Boolean(string="Fabric Is Cut Here", help="Fabric leaves stock when this stage is finished.")
    optional = fields.Boolean(string="Only on Some Garments", help="Not suggested on a new garment type, for example embroidery.")
    staff_id = fields.Many2one("tailor.staff", string="Usually Done By", check_company=True, help="Filled in on new work. You can change it.")

    @api.model
    def _setup(self, company):
        Stage = self.env["tailor.stage"].sudo().with_context(active_test=False)
        if Stage.search_count([("company_id", "=", company.id)], limit=1):
            return
        Stage.create([{"name": name, "kind": kind, "sequence": (i + 1) * 10, "takes_fabric": i == 0, "optional": i == 1, "company_id": company.id} for i, (name, kind) in enumerate((
            (self.env._("Cutting"), "work"), (self.env._("Embroidery"), "work"), (self.env._("Stitching"), "work"), (self.env._("Trial"), "trial"),
            (self.env._("Alteration"), "alteration"), (self.env._("Finishing"), "work"), (self.env._("Ready"), "ready"), (self.env._("Delivered"), "delivered")))])

    @api.model
    def _special(self, kind, company):
        self._setup(company)
        stage = self.env["tailor.stage"].sudo().search([("company_id", "=", company.id), ("kind", "=", kind)], limit=1)
        if not stage:
            raise UserError(self.env._("Add a stage of type %s in Settings, Stages.", dict(self._fields["kind"]._description_selection(self.env))[kind]))
        return stage.with_env(self.env)

    @api.constrains("kind", "company_id", "active")
    def _check_kind(self):
        for stage in self.filtered(lambda s: s.active and s.kind != "work"):
            if self.search_count([("company_id", "=", stage.company_id.id), ("kind", "=", stage.kind)]) > 1:
                raise ValidationError(self.env._("There can be only one stage of type %s.", dict(self._fields["kind"]._description_selection(self.env))[stage.kind]))

    def write(self, vals):
        if ("kind" in vals and any(s.kind != vals["kind"] and (s.kind != "work" or s._used()) for s in self)) or (vals.get("active") is False and any(s.kind != "work" for s in self)):
            raise UserError(self.env._("Trial, Alteration, Ready and Delivered are needed by the app. You can rename and move them."))
        if vals.get("active") is False and self.env["tailor.task"].sudo().search_count([("stage_id", "in", self.ids), ("state", "!=", "done"), ("garment_id.state", "in", ("work", "ready"))]):
            raise UserError(self.env._("There is still open work in this stage."))
        return super().write(vals)

    def _used(self):
        return bool(self.env["tailor.task"].sudo().search_count([("stage_id", "in", self.ids)], limit=1))

    @api.ondelete(at_uninstall=False)
    def _unlink_except_needed(self):
        for stage in self:
            if stage.kind != "work" or stage._used():
                raise UserError(self.env._("%s is needed or was used. Archive a stage you no longer work with.", stage.name))
