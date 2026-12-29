# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import float_compare, float_round

from . import compat
from .tailor_branch import COUNTER, MANAGER, need

STATES = [("draft", "New"), ("work", "In Work"), ("ready", "Ready"), ("delivered", "Delivered"), ("cancelled", "Cancelled"), ("refunded", "Taken Back")]


class TailorGarment(models.Model):
    """One garment on an order, or several that are exactly alike. It has a tag, a place in the workshop and a price."""
    _name = "tailor.garment"
    _description = "Garment"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "urgent desc, promised_date, order_id, sequence, id"
    _rec_names_search = ["code", "person_id.name", "client_id.name", "client_id.phone", "order_id.name"]
    _check_company_auto = True

    order_id = fields.Many2one("tailor.order", string="Order", required=True, ondelete="cascade", index=True, check_company=True)
    sequence = fields.Integer(default=10)
    code = fields.Char(string="Tag No.", readonly=True, copy=False, index=True)
    company_id = fields.Many2one(related="order_id.company_id", store=True, index=True, precompute=True)
    branch_id = fields.Many2one(related="order_id.branch_id", store=True, index=True, precompute=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    client_id = fields.Many2one(related="order_id.client_id", string="Customer", store=True, index=True, precompute=True)
    urgent = fields.Boolean(related="order_id.urgent", store=True)
    order_state = fields.Selection(related="order_id.state", string="Order Status")
    type_id = fields.Many2one("tailor.garment.type", string="Garment", required=True, check_company=True, ondelete="restrict", index=True)
    person_id = fields.Many2one("tailor.client", string="For", check_company=True, ondelete="restrict", index=True, compute="_compute_person_id", store=True, readonly=False, precompute=True,
                                domain="['|', ('id', '=', client_id), ('parent_id', '=', client_id)]")
    quantity = fields.Integer(string="Pieces", default=1, required=True, help="More than one only for pieces that are exactly alike.")
    set_id = fields.Many2one("tailor.measure.set", string="Measurements or Size", check_company=True, ondelete="restrict", index=True, compute="_compute_set_id", store=True, readonly=False,
                             precompute=True, domain="[('type_id', '=', type_id), '|', ('is_size', '=', True), ('client_id', '=', person_id)]")
    size = fields.Char(related="set_id.size")
    set_missing = fields.Boolean(string="No Measurements", compute="_compute_set_missing", store=True)
    measures = fields.Text(string="Values", compute="_compute_measures")
    design_ids = fields.One2many("tailor.garment.design", "garment_id", string="Design", copy=True)
    design_text = fields.Char(string="Design Chosen", compute="_compute_design_text")
    note = fields.Text(string="Instructions")
    photo_ids = fields.One2many("tailor.garment.photo", "garment_id", string="Photos and Sketches", copy=True)
    promised_date = fields.Date(string="Promised", compute="_compute_promised_date", store=True, readonly=False, precompute=True, index=True)

    # Fabric and trims
    fabric_from = fields.Selection([("none", "None"), ("own", "Customer's Own"), ("stock", "From Our Shelf")], string="Fabric", required=True, default="none")
    cloth_id = fields.Many2one("tailor.cloth", string="Customer's Fabric", check_company=True, ondelete="restrict", copy=False, domain="[('client_id', '=', client_id)]")
    fabric_id = fields.Many2one("product.product", string="Our Fabric", check_company=True, ondelete="restrict", domain="[('type', '!=', 'service')]")
    fabric_planned = fields.Float(string="Metres Planned", compute="_compute_fabric_planned", store=True, readonly=False, precompute=True, digits=compat.QTY_DIGITS)
    fabric_used = fields.Float(string="Metres Used", copy=False, digits=compat.QTY_DIGITS)
    fabric_taken = fields.Boolean(string="Cut", readonly=True, copy=False)
    fabric_diff = fields.Float(string="More Than Planned", compute="_compute_fabric_diff", store=True, digits=compat.QTY_DIGITS)
    fabric_short = fields.Boolean(compute="_compute_fabric_short")
    trim_ids = fields.One2many("tailor.garment.trim", "garment_id", string="Trims", copy=False)

    # Price, hidden from the workshop
    base_price = fields.Monetary(string="Making Price", compute="_compute_base_price", store=True, readonly=False, precompute=True, groups=COUNTER)
    design_extra = fields.Monetary(string="Design Extra", compute="_compute_design_extra", store=True, groups=COUNTER, compute_sudo=True)
    discount = fields.Float(string="Disc. %", digits="Discount", copy=False, groups=COUNTER)
    tax_ids = fields.Many2many("account.tax", string="Taxes", compute="_compute_tax_ids", store=True, readonly=False, precompute=True, check_company=True, groups=COUNTER,
                               domain="[('type_tax_use', '=', 'sale'), ('company_id', '=', company_id)]")
    net_unit = fields.Float(string="Price per Piece", compute="_compute_net_unit", store=True, digits=(16, 6), groups=COUNTER, compute_sudo=True)
    fabric_price = fields.Monetary(string="Fabric Price", compute="_compute_fabric_price", store=True, readonly=False, precompute=True, groups=COUNTER)
    fabric_tax_ids = fields.Many2many("account.tax", "tailor_garment_fabric_tax_rel", string="Fabric Taxes", compute="_compute_fabric_tax_ids", store=True, groups=COUNTER, compute_sudo=True)
    fabric_net = fields.Float(string="Fabric Net Price", compute="_compute_fabric_net", store=True, digits=(16, 6), groups=COUNTER, compute_sudo=True)
    price_total = fields.Monetary(string="Amount", compute="_compute_price_total", store=True, groups=COUNTER, compute_sudo=True)
    billed = fields.Boolean(readonly=True, copy=False)

    # Workshop
    state = fields.Selection(STATES, string="Status", required=True, default="draft", readonly=True, copy=False, tracking=True, index=True)
    stage_id = fields.Many2one("tailor.stage", string="Stage", copy=False, index=True, ondelete="restrict", check_company=True, group_expand="_group_expand_stage_id", tracking=True)
    stage_kind = fields.Selection(related="stage_id.kind")
    task_ids = fields.One2many("tailor.task", "garment_id", string="Steps", copy=False)
    trial_ids = fields.One2many("tailor.trial", "garment_id", string="Trials", copy=False)
    rework_ids = fields.One2many("tailor.rework", "garment_id", string="Alterations and Problems", copy=False)
    rework_count = fields.Integer(string="Alterations", compute="_compute_rework_count", store=True)
    trial_date = fields.Date(string="Next Trial", compute="_compute_trial_date", store=True, index=True)
    staff_id = fields.Many2one("tailor.staff", string="Now With", compute="_compute_staff_id", store=True, index=True)
    done_quantity = fields.Integer(string="Pieces Ready", compute="_compute_done_quantity")
    ready_date = fields.Date(string="Ready Since", readonly=True, copy=False)
    delivered_date = fields.Date(string="Delivered On", readonly=True, copy=False)
    late = fields.Boolean(compute="_compute_late")
    came_back = fields.Boolean(string="Came Back", readonly=True, copy=False)
    refunded_percent = fields.Float(string="Refunded (%)", readonly=True, copy=False, groups=COUNTER)
    color = fields.Integer(compute="_compute_late")

    compat.sql_constraints(locals(), ("numbers", "CHECK(quantity > 0 AND fabric_planned >= 0 AND fabric_used >= 0 AND discount >= 0 AND discount <= 100)",
                                      "Pieces must be above zero, metres not negative, and discounts between 0 and 100."))

    # ------------------------------------------------------------------ filled in; one method per field for Odoo 20
    @api.depends("order_id.client_id")
    def _compute_person_id(self):
        for g in self:
            payer = g.order_id.client_id
            if not g.person_id or (g.person_id != payer and g.person_id.parent_id != payer):
                g.person_id = payer if payer.kind == "person" else False

    @api.depends("person_id", "type_id")
    def _compute_set_id(self):
        for g in self:
            fits = g.set_id and g.set_id.type_id == g.type_id and (g.set_id.is_size or g.set_id.client_id == g.person_id)
            g.set_id = g.set_id if fits else (g.person_id._latest_set(g.type_id._origin or g.type_id) if g.person_id and g.type_id else False)

    @api.depends("set_id", "type_id.measure_ids")
    def _compute_set_missing(self):
        for g in self:
            g.set_missing = bool(g.type_id.measure_ids and not g.set_id)

    @api.depends("set_id")
    def _compute_measures(self):
        for g in self:
            g.measures = g.set_id._text() if g.set_id else ""

    @api.depends("design_ids.choice_id", "design_ids.note")
    def _compute_design_text(self):
        for g in self:
            g.design_text = ", ".join("%s: %s" % (d.group_id.name, " ".join(filter(None, [d.choice_id.name, d.note and "(%s)" % d.note]))) for d in g.design_ids if d.choice_id or d.note)

    @api.depends("order_id.promised_date")
    def _compute_promised_date(self):
        for g in self:
            g.promised_date = g.order_id.promised_date

    @api.depends("type_id", "quantity", "fabric_from")
    def _compute_fabric_planned(self):
        for g in self:
            g.fabric_planned = 0.0 if g.fabric_from == "none" else g.fabric_planned if g.fabric_taken else g.type_id.fabric_metres * g.quantity

    @api.depends("fabric_planned", "fabric_used", "fabric_taken")
    def _compute_fabric_diff(self):
        for g in self:
            g.fabric_diff = g.fabric_used - g.fabric_planned if g.fabric_taken else 0.0

    @api.depends("cloth_id.left", "fabric_from", "fabric_id", "fabric_planned", "fabric_taken", "state")
    def _compute_fabric_short(self):
        for g in self:
            if g.state not in ("draft", "work") or g.fabric_taken:
                g.fabric_short = False
            elif g.fabric_from == "own":
                g.fabric_short = bool(g.cloth_id) and g.cloth_id.sudo().left < -0.0001
            else:
                fabric = g.fabric_id.sudo().with_company(g.company_id or self.env.company)
                g.fabric_short = bool(g.fabric_from == "stock" and fabric and compat.is_stocked(fabric) and g.branch_id and
                                      fabric.with_context(location=g.branch_id._stock_location().id).qty_available < g.fabric_planned)

    @api.depends("type_id")
    def _compute_base_price(self):
        for g in self:
            g.base_price = g.type_id.price

    @api.depends("design_ids.price")
    def _compute_design_extra(self):
        for g in self:
            g.design_extra = sum(g.design_ids.mapped("price"))

    @api.depends("type_id")
    def _compute_tax_ids(self):
        for g in self:
            company = g.order_id.company_id or self.env.company
            g.tax_ids = g.type_id.sudo().tax_ids.filtered(lambda t: t.company_id == company)

    def _urgent(self):
        return 1 + (self.order_id.urgent_percent / 100.0 if self.order_id.urgent else 0.0)

    @api.depends("base_price", "design_extra", "discount", "order_id.discount", "order_id.urgent", "order_id.urgent_percent")
    def _compute_net_unit(self):
        for g in self:
            g.net_unit = g.order_id._net((g.base_price + g.design_extra) * g._urgent(), g.discount, g.order_id.discount)

    @api.depends("fabric_id", "fabric_from", "type_id")
    def _compute_fabric_price(self):
        for g in self:
            g.fabric_price = g._fabric_list()

    def _fabric_list(self):
        self.ensure_one()
        if self.fabric_from != "stock" or not self.fabric_id or self.type_id.fabric_included:
            return 0.0
        return self.fabric_id.sudo().with_company(self.order_id.company_id or self.env.company).lst_price

    @api.depends("fabric_id")
    def _compute_fabric_tax_ids(self):
        for g in self:
            company = g.order_id.company_id or self.env.company
            g.fabric_tax_ids = g.fabric_id.sudo().taxes_id.filtered(lambda t: t.company_id == company)

    @api.depends("fabric_price", "discount", "order_id.discount")
    def _compute_fabric_net(self):
        for g in self:
            g.fabric_net = g.order_id._net(g.fabric_price, g.discount, g.order_id.discount)

    @api.depends("net_unit", "quantity", "tax_ids", "fabric_net", "fabric_planned", "fabric_tax_ids", "fabric_from", "order_id.tax_mode")
    def _compute_price_total(self):
        for g in self:
            currency, mode = g.currency_id or self.env.company.currency_id, g.order_id.tax_mode
            total = compat.compute_taxes(g.tax_ids, g.net_unit, currency, g.quantity, g.type_id.sudo().product_id, None, mode)["total_included"]
            if g.fabric_from == "stock" and g.fabric_id:
                total += compat.compute_taxes(g.fabric_tax_ids, g.fabric_net, currency, g.fabric_planned, g.fabric_id, None, mode)["total_included"]
            g.price_total = total

    # ------------------------------------------------------------------ workshop figures
    @api.depends("rework_ids")
    def _compute_rework_count(self):
        for g in self:
            g.rework_count = len(g.rework_ids)

    @api.depends("trial_ids.state", "trial_ids.date")
    def _compute_trial_date(self):
        for g in self:
            g.trial_date = min(g.trial_ids.filtered(lambda t: t.state == "planned").mapped("date"), default=False)

    @api.depends("stage_id", "task_ids.state", "task_ids.staff_id", "task_ids.stage_id")
    def _compute_staff_id(self):
        for g in self:
            here = g.sudo().task_ids.filtered(lambda t: t.state != "done" and t.stage_id == g.stage_id)
            g.staff_id = (here.filtered(lambda t: t.state == "doing") or here).staff_id[:1]

    @api.depends("task_ids.state", "task_ids.quantity", "trial_ids.state", "state")
    def _compute_done_quantity(self):
        """How many pieces have every step behind them, so a lot can go out before the rest."""
        for g in self:
            tasks = g.sudo().task_ids
            if g.state not in ("work", "ready") or g.trial_ids.filtered(lambda t: t.state == "planned"):
                g.done_quantity = 0
            elif g.state == "ready":
                g.done_quantity = g.quantity
            else:
                g.done_quantity = max(min([g.quantity - sum(tasks.filtered(lambda t: t.stage_id == s and t.state != "done").mapped("quantity")) for s in tasks.stage_id], default=0), 0)

    @api.depends("promised_date", "state")
    def _compute_late(self):
        for g in self:
            g.late = bool(g.state in ("work", "ready") and g.promised_date and g.promised_date < (g.branch_id or self.env["tailor.branch"])._today())
            g.color = 1 if g.late and g.state == "work" else 3 if g.urgent and g.state == "work" else 0

    @api.depends("code", "type_id", "person_id")
    def _compute_display_name(self):
        for g in self:
            g.display_name = " ".join(filter(None, [g.code, g._short()]))

    @api.model
    def _group_expand_stage_id(self, stages, domain, order=None):
        return self.env["tailor.stage"].search([("company_id", "in", self.env.companies.ids), ("kind", "!=", "delivered")]) | stages

    def _short(self):
        self.ensure_one()
        what = self.type_id.name or ""
        if self.set_id.is_size:
            what += " %s" % self.set_id.size
        if self.quantity > 1:
            what = "%s x %s" % (self.quantity, what)
        return self.env._("%(what)s for %(who)s", what=what, who=self.person_id.name) if self.person_id and self.person_id != self.client_id else what

    def _bill_text(self):
        self.ensure_one()
        parts = [" ".join(filter(None, [self._short(), self.code and "(%s)" % self.code]))]
        if self.design_text:
            parts.append(self.design_text)
        if self.urgent:
            parts.append(self.env._("Urgent"))
        off = 100 - (1 - self.discount / 100.0) * (1 - self.order_id.discount / 100.0) * 100
        if off > 0.005:
            parts.append(self.env._("Less %s%%", "%g" % round(off, 2)))
        return "\n".join(parts)

    # ------------------------------------------------------------------ rules
    @api.constrains("fabric_from", "cloth_id", "fabric_id")
    def _check_fabric(self):
        for g in self:
            if g.fabric_from == "own" and not g.cloth_id:
                raise ValidationError(self.env._("Choose or add the customer's fabric for %s.", g._short()))
            if g.fabric_from == "stock" and not g.fabric_id:
                raise ValidationError(self.env._("Choose the fabric for %s.", g._short()))
            if g.cloth_id and g.fabric_from == "own" and g.cloth_id.client_id != g.client_id:
                raise ValidationError(self.env._("%s belongs to another customer.", g.cloth_id.name))

    @api.constrains("person_id", "set_id", "type_id")
    def _check_person(self):
        for g in self:
            if g.person_id and g.client_id not in (g.person_id | g.person_id.parent_id):
                raise ValidationError(self.env._("%(person)s does not belong to %(client)s.", person=g.person_id.name, client=g.client_id.name))
            if g.set_id and (g.set_id.type_id != g.type_id or (not g.set_id.is_size and g.set_id.client_id != g.person_id)):
                raise ValidationError(self.env._("These measurements are for another person or garment."))

    @api.constrains("base_price", "fabric_price")
    def _check_price(self):
        if any(g.sudo().base_price < 0 or g.sudo().fabric_price < 0 for g in self):
            raise ValidationError(self.env._("Prices can't be negative. Use the discount."))

    def _guard(self):
        if self.env.su or self.env.user.has_group(MANAGER):
            return
        for g in self.filtered(lambda g: not g.billed and g.state != "cancelled"):
            limit = g.branch_id.discount_limit
            normal = (g.type_id.price + sum(d.choice_id.price for d in g.design_ids)) * g._urgent()
            for listed, net in ((normal, g.net_unit), (g._fabric_list(), g.fabric_net)):
                if listed > 0 and (1 - net / listed) * 100 > limit + 0.005:
                    raise AccessError(self.env._("You may give up to %(limit)s%% off. Ask a manager for more on %(item)s.", limit="%g" % limit, item=g._short()))

    OWN = {"state", "code", "fabric_taken", "billed", "ready_date", "delivered_date", "came_back", "refunded_percent", "net_unit", "fabric_net", "price_total", "design_extra"}
    PRICED = {"type_id", "quantity", "base_price", "discount", "tax_ids", "fabric_price", "fabric_from", "fabric_id", "cloth_id", "fabric_planned", "design_ids"}
    FIXED = {"type_id", "quantity", "fabric_from", "fabric_id", "cloth_id"}  # once work started

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                for key in self.OWN | {"stage_id"}:
                    vals.pop(key, None)
        garments = super().create(vals_list)
        garments.order_id._check_open()
        garments._fill_design()
        garments._guard()
        # Added to an order that is already in work: starts right away.
        garments.filtered(lambda g: g.order_id.state in ("confirmed", "part") and g.state == "draft")._start()
        return garments

    def write(self, vals):
        if self.env.su:
            return super().write(vals)
        if self.OWN & set(vals) or "order_id" in vals:
            raise AccessError(self.env._("Use the buttons on the garment."))
        if "stage_id" in vals:
            stage = self.env["tailor.stage"].browse(vals.pop("stage_id"))
            for g in self:
                g._move_to(stage)
            if not vals:
                return True
        if self.PRICED & set(vals) and any(g.billed or g.state in ("cancelled", "refunded") for g in self):
            raise UserError(self.env._("This garment was already billed or cancelled."))
        for g in self:
            started = g.state != "draft" and (g.fabric_taken or g.sudo().task_ids.filtered(lambda t: t.state != "todo"))
            changed = {k for k in self.FIXED & set(vals) if (g[k].id if g._fields[k].relational else g[k]) != vals[k]}
            if started and changed:
                raise UserError(self.env._("Work on %s has started, so the garment, pieces and fabric can't change. Cancel it and add a new one.", g.display_name))
        used = {g: g.fabric_used for g in self} if "fabric_used" in vals else {}
        old_type = {g: g.type_id for g in self} if "type_id" in vals else {}
        res = super().write(vals)
        for g, before in used.items():
            if g.fabric_taken:
                g.sudo()._move_fabric(g.fabric_used - before)
        changed = self.filtered(lambda g: g in old_type and old_type[g] != g.type_id)
        for g in changed:
            g.sudo().design_ids.filtered(lambda d: d.group_id.type_id != g.type_id).unlink()
            if g.state == "work":
                g.sudo().task_ids.with_context(tailor_quiet=True).unlink()
                g.sudo().trim_ids.unlink()
                g.sudo().state = "draft"
        changed._fill_design()
        changed.filtered(lambda g: g.order_id.state in ("confirmed", "part") and g.state == "draft")._start()
        if "quantity" in vals:
            for g in self.filtered(lambda g: g.state == "work"):
                for stage in g.sudo().task_ids.stage_id:
                    same = g.sudo().task_ids.filtered(lambda t: t.stage_id == stage)
                    same[1:].with_context(tailor_quiet=True).unlink()
                    same[:1].quantity = g.quantity
                for trim in g.sudo().trim_ids:
                    trim.quantity = trim.each * g.quantity
        if self.PRICED & set(vals):
            self._guard()
        return res

    @api.ondelete(at_uninstall=False)
    def _unlink_except_draft(self):
        for g in self:
            if g.state != "draft" and g.order_id.state != "draft":
                raise UserError(self.env._("%s is in the workshop. Cancel it instead.", g.display_name))

    def _fill_design(self):
        """One line per design question of the garment, so nothing is forgotten."""
        for g in self.sudo():
            missing = g.type_id.group_ids - g.design_ids.group_id
            if missing:
                self.env["tailor.garment.design"].sudo().create([{"garment_id": g.id, "group_id": group.id, "sequence": group.sequence} for group in missing])

    @api.onchange("type_id")
    def _onchange_type_id(self):
        if self.type_id and self.design_ids.group_id.type_id != self.type_id:
            self.design_ids = [(5, 0, 0)] + [(0, 0, {"group_id": group.id, "sequence": group.sequence}) for group in self.type_id.group_ids]

    # ------------------------------------------------------------------ into the workshop
    def _start(self):
        """Tag, steps, trims and first trial."""
        for g in self.sudo().sorted(lambda g: (g.sequence, g.id)):
            order = g.order_id
            if not g.code:
                g.code = g._next_code()
            g.write({"state": "work", "trim_ids": [(5, 0, 0)] + [(0, 0, {"product_id": t.product_id.id, "each": t.quantity, "quantity": t.quantity * g.quantity}) for t in g.type_id.trim_ids]})
            self.env["tailor.task"].sudo().create([{"garment_id": g.id, "stage_id": stage.id, "quantity": g.quantity, "staff_id": stage.staff_id.id}
                                                   for stage in g.type_id.stage_ids if stage.active and stage.kind == "work"])
            if g.type_id.needs_trial and order.kind != "bulk":
                self.env["tailor.trial"].sudo().create({"garment_id": g.id, "date": order.trial_date or order.date})
            g._refresh()

    def _next_code(self):
        self.ensure_one()
        numbers = [int(c.rsplit("-", 1)[1]) for c in self.search([("order_id", "=", self.order_id.id), ("code", "!=", False)]).mapped("code")]
        return "%s-%s" % (self.order_id.name, max(numbers, default=0) + 1)

    def _refresh(self):
        """The garment stands where the first thing is still open. Fabric and trims leave stock on the way."""
        Stage = self.env["tailor.stage"]
        for g in self.sudo():
            if g.state not in ("work", "ready"):
                continue
            tasks = g.task_ids.filtered(lambda t: t.state != "done")
            cutting = g.task_ids.filtered(lambda t: t.stage_id.takes_fabric)
            ready = not tasks and not g.trial_ids.filtered(lambda t: t.state == "planned")
            if not g.fabric_taken and g.fabric_from != "none" and ((cutting and not cutting.filtered(lambda t: t.state != "done")) or (ready and not cutting)):
                g._take_fabric()
            alteration = tasks.filtered(lambda t: t.stage_id.kind == "alteration")
            places = alteration.stage_id[:1] or tasks.stage_id
            if g.trial_ids.filtered(lambda t: t.state == "planned") and not alteration:
                places |= Stage._special("trial", g.company_id)
            stage = places.sorted(lambda s: (s.sequence, s.id))[:1] or Stage._special("ready", g.company_id)
            vals = {}
            if g.stage_id != stage:
                vals["stage_id"] = stage.id
            if ready and g.state != "ready":
                vals.update(state="ready", ready_date=g.branch_id._today())
                g._take_trims()
            elif not ready and g.state != "work":
                vals.update(state="work", ready_date=False)
            if vals:
                g.write(vals)
        self.order_id._refresh_state()

    def _take_fabric(self):
        self.ensure_one()
        used = self.fabric_used or self.fabric_planned
        self.write({"fabric_used": used, "fabric_taken": True})
        self._move_fabric(used)

    def _move_fabric(self, metres):
        """Take fabric from the shelf, or put it back when less was used."""
        self.ensure_one()
        if self.fabric_from == "stock" and metres:
            self.branch_id._stock_out([(self.fabric_id, abs(metres))], self.code, back=metres < 0)

    def _take_trims(self):
        self.ensure_one()
        todo = self.trim_ids.filtered(lambda t: not t.taken)
        self.branch_id._stock_out([(t.product_id, t.quantity) for t in todo], self.code)
        todo.write({"taken": True})

    def _move_to(self, stage):
        """Someone dragged the garment to another stage."""
        self.ensure_one()
        need(self.env, COUNTER, self.env._("Use Done on your own work. The counter moves garments between stages."))
        compat.check_access(self, "write")
        if self.state not in ("work", "ready"):
            raise UserError(self.env._("%s is not in the workshop.", self.display_name))
        if stage == self.stage_id:
            return
        g = self.sudo()
        if stage.kind == "delivered":
            raise UserError(self.env._("Press Deliver on the order, so the bill is made too."))
        if stage.kind == "alteration":
            raise UserError(self.env._("Press Alteration or Problem on the garment, so the workshop knows what to change."))
        tasks, limit = g.task_ids, (stage.sequence, stage.id)
        planned = g.trial_ids.filtered(lambda t: t.state == "planned")
        trial_at = self.env["tailor.stage"]._special("trial", g.company_id)
        if planned and (stage.kind == "ready" or limit > (trial_at.sequence, trial_at.id)):
            raise UserError(self.env._("Record the result of the trial first."))
        before = tasks.filtered(lambda t: t.state != "done" and (stage.kind == "ready" or t.stage_id.kind == "alteration" or (t.stage_id.sequence, t.stage_id.id) < limit))
        before._finish()
        if stage.kind == "trial" and not planned:
            self.env["tailor.trial"].sudo().create({"garment_id": g.id, "date": g.branch_id._today()})
        elif stage.kind == "work":
            here = tasks.filtered(lambda t: t.stage_id == stage)
            if not here:
                self.env["tailor.task"].sudo().create({"garment_id": g.id, "stage_id": stage.id, "quantity": g.quantity, "staff_id": stage.staff_id.id})
            elif not here.filtered(lambda t: t.state != "done"):
                here.filtered(lambda t: t.kind == "normal")._reopen() if here.filtered(lambda t: t.kind == "normal") else here[-1:]._reopen()
        g._refresh()

    def _split(self, pieces):
        """Take finished pieces out of a larger garment line, so they can be delivered on their own."""
        self.ensure_one()
        g = self.sudo()
        if not 0 < pieces < g.quantity:
            raise UserError(self.env._("Choose between 1 and %s pieces.", g.quantity - 1))
        share = pieces / g.quantity
        digits = self.env["decimal.precision"].precision_get(compat.QTY_DIGITS)
        part = lambda value: float_round(value * share, precision_digits=digits)
        new = g.with_context(mail_notrack=True).copy({
            "order_id": g.order_id.id, "quantity": pieces, "discount": g.discount, "cloth_id": g.cloth_id.id, "set_id": g.set_id.id, "person_id": g.person_id.id,
            "sequence": g.sequence, "promised_date": g.promised_date, "design_ids": [], "state": "work", "fabric_planned": part(g.fabric_planned),
            "fabric_used": part(g.fabric_used), "fabric_taken": g.fabric_taken, "came_back": g.came_back, "stage_id": g.stage_id.id, "base_price": g.base_price, "fabric_price": g.fabric_price,
            "tax_ids": [(6, 0, g.tax_ids.ids)], "code": g._next_code()})
        new.design_ids.unlink()
        for design in g.design_ids:
            design.copy({"garment_id": new.id, "price": design.price})
        for trim in g.trim_ids:
            trim.copy({"garment_id": new.id, "quantity": part(trim.quantity), "taken": trim.taken})
            trim.quantity -= part(trim.quantity)
        for stage in g.task_ids.stage_id:
            left = pieces
            for task in g.task_ids.filtered(lambda t: t.stage_id == stage).sorted(lambda t: (t.state != "done", t.id)):
                take = min(task.quantity, left)
                if take == task.quantity:
                    task.with_context(tailor_quiet=True).garment_id = new
                elif take:
                    task._split(take).garment_id = new
                left -= take
                if not left:
                    break
        g.write({"quantity": g.quantity - pieces, "fabric_planned": g.fabric_planned - new.fabric_planned, "fabric_used": g.fabric_used - new.fabric_used})
        (g | new)._refresh()
        return new.with_env(self.env)

    # ------------------------------------------------------------------ buttons
    def _wizard(self, name, model, **context):
        return {"type": "ir.actions.act_window", "name": name, "res_model": model, "view_mode": "form", "target": "new",
                "context": {"default_" + k: v for k, v in context.items()}}

    def action_open(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "name": self.display_name, "res_model": "tailor.garment", "view_mode": "form", "res_id": self.id}

    def action_open_order(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "name": self.order_id.name, "res_model": "tailor.order", "view_mode": "form", "res_id": self.order_id.id}

    def action_give_work(self):
        garments = self.filtered(lambda g: g.state == "work")
        if not garments:
            raise UserError(self.env._("Choose garments that are in the workshop."))
        return self._wizard(self.env._("Give Work"), "tailor.give", garment_ids=[(6, 0, garments.ids)])

    def action_trial(self):
        self.ensure_one()
        trial = self.trial_ids.filtered(lambda t: t.state == "planned")[:1]
        if not trial:
            if self.state not in ("work", "ready"):
                raise UserError(self.env._("%s is not in the workshop.", self.display_name))
            need(self.env, COUNTER, self.env._("Ask the counter to plan a trial."))
            trial = self.env["tailor.trial"].sudo().create({"garment_id": self.id, "date": self.branch_id._today()}).with_env(self.env)
        return self._wizard(self.env._("Trial Result"), "tailor.trial.result", trial_id=trial.id)

    def action_problem(self):
        self.ensure_one()
        return self._wizard(self.env._("Alteration or Problem"), "tailor.problem", garment_id=self.id)

    def action_deliver(self):
        self.order_id.ensure_one()
        return self.order_id.action_deliver()

    def action_cancel(self):
        self.ensure_one()
        return self.order_id._wizard(self.env._("Cancel"), "tailor.cancel", garment_ids=[(6, 0, self.ids)])

    def action_refund(self):
        self.ensure_one()
        return self._wizard(self.env._("Take Back and Refund"), "tailor.refund", garment_id=self.id)

    def action_whatsapp(self):
        """Ready or trial message, whichever fits. Opens WhatsApp; the user presses send."""
        self.ensure_one()
        branch = self.branch_id
        if self.trial_date:
            return self.order_id._message(branch.trial_text, self, self.trial_date)
        if self.state == "ready":
            return self.order_id._message(branch.ready_text, self)
        return self.order_id.action_whatsapp()

    def action_print_tags(self):
        garments = self.filtered(lambda g: g.code and g.state != "cancelled")
        if not garments:
            raise UserError(self.env._("Tags are ready after the order is confirmed."))
        return self.env.ref("scidecs_tailoring.report_tag").report_action(garments)

    def action_print_card(self):
        garments = self.filtered(lambda g: g.state != "cancelled")
        if not garments:
            raise UserError(self.env._("There are no garments to print."))
        return self.env.ref("scidecs_tailoring.report_card").report_action(garments)


class TailorGarmentDesign(models.Model):
    _name = "tailor.garment.design"
    _description = "Design of a Garment"
    _order = "garment_id, sequence, id"

    garment_id = fields.Many2one("tailor.garment", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="garment_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    type_id = fields.Many2one(related="garment_id.type_id", string="Garment Type")
    sequence = fields.Integer(default=10)
    group_id = fields.Many2one("tailor.choice.group", string="Design", required=True, ondelete="restrict", domain="[('type_id', '=', type_id)]")
    choice_id = fields.Many2one("tailor.choice", string="Choice", ondelete="restrict", domain="[('group_id', '=', group_id)]")
    price = fields.Monetary(string="Extra", compute="_compute_price", store=True, readonly=False, groups=COUNTER)
    note = fields.Char()

    @api.depends("choice_id")
    def _compute_price(self):
        for line in self:
            line.price = line.choice_id.price

    @api.constrains("choice_id", "group_id", "price")
    def _check_choice(self):
        for line in self:
            if line.choice_id and line.choice_id.group_id != line.group_id:
                raise ValidationError(self.env._("%(choice)s is not a choice for %(design)s.", choice=line.choice_id.name, design=line.group_id.name))
            if line.sudo().price < 0:
                raise ValidationError(self.env._("An extra price can't be negative."))

    def _check_change(self):
        if not self.env.su and any(g.billed or g.state in ("cancelled", "refunded") for g in self.garment_id):
            raise UserError(self.env._("This garment was already billed or cancelled."))

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._check_change()
        lines.garment_id._guard()
        return lines

    def write(self, vals):
        if {"choice_id", "price", "group_id"} & set(vals):
            self._check_change()
        res = super().write(vals)
        if {"choice_id", "price"} & set(vals):
            self.garment_id._guard()
        return res

    def unlink(self):
        self._check_change()
        return super().unlink()


class TailorGarmentPhoto(models.Model):
    _name = "tailor.garment.photo"
    _description = "Photo or Sketch"
    _inherit = ["image.mixin"]
    _order = "id"

    garment_id = fields.Many2one("tailor.garment", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="garment_id.company_id", store=True, index=True)
    name = fields.Char(string="Shows", required=True, default=lambda self: self.env._("Design"))


class TailorGarmentTrim(models.Model):
    _name = "tailor.garment.trim"
    _description = "Trim of a Garment"
    _order = "garment_id, id"

    garment_id = fields.Many2one("tailor.garment", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="garment_id.company_id", store=True, index=True)
    product_id = fields.Many2one("product.product", string="Trim", required=True, ondelete="restrict", domain="[('type', '!=', 'service')]")
    uom_id = fields.Many2one(related="product_id.uom_id", string="Unit")
    each = fields.Float(string="For One Piece", digits=compat.QTY_DIGITS)
    quantity = fields.Float(required=True, default=1.0, digits=compat.QTY_DIGITS)
    taken = fields.Boolean(string="Taken From Stock", readonly=True)

    compat.sql_constraints(locals(), ("positive", "CHECK(quantity >= 0)", "The quantity can't be negative."))

    def _check_change(self):
        if not self.env.su and any(t.taken for t in self):
            raise UserError(self.env._("These trims already left stock. Correct the stock in Inventory."))

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                vals.pop("taken", None)
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su and "taken" in vals:
            raise AccessError(self.env._("Trims leave stock when the garment is ready."))
        self._check_change()
        return super().write(vals)

    def unlink(self):
        self._check_change()
        return super().unlink()
