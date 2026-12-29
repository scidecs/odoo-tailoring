# -*- coding: utf-8 -*-
from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools.misc import format_date

from . import compat
from .tailor_branch import UNITS

EIGHTHS = {0: "", 1: "1/8", 2: "1/4", 3: "3/8", 4: "1/2", 5: "5/8", 6: "3/4", 7: "7/8"}


def show(value, unit):
    """15.5 inches as 15 1/2, centimetres as a plain number."""
    if not value:
        return "-"
    if unit == "in" and abs(value * 8 - round(value * 8)) < 0.001:
        whole, part = divmod(int(round(value * 8)), 8)
        return " ".join(filter(None, [str(whole) if whole or not part else "", EIGHTHS[part]]))
    return "%g" % round(value, 2)


def convert(value, old, new):
    if old == new or not value:
        return value
    # Tape marks: an eighth of an inch, or a millimetre.
    return round(value * 2.54, 1) if new == "cm" else round(value / 2.54 * 8) / 8


class TailorMeasureField(models.Model):
    """One thing to measure, such as chest or sleeve. Garment types share them."""
    _name = "tailor.measure.field"
    _description = "Measurement"
    _order = "sequence, name"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    hint = fields.Char(string="How to Measure")
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)


class TailorTypeMeasure(models.Model):
    _name = "tailor.type.measure"
    _description = "Measurement on a Garment"
    _order = "type_id, sequence, id"

    type_id = fields.Many2one("tailor.garment.type", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="type_id.company_id", store=True, index=True)
    sequence = fields.Integer(default=10)
    field_id = fields.Many2one("tailor.measure.field", string="Measurement", required=True, ondelete="restrict", domain="[('company_id', '=', company_id)]")
    required = fields.Boolean(string="Needed")

    compat.sql_constraints(locals(), ("field_uniq", "unique(type_id, field_id)", "This measurement is already on the garment."))


class TailorMeasureSet(models.Model):
    """The measurements of one person for one garment on one day, or a standard size."""
    _name = "tailor.measure.set"
    _description = "Measurement Set"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date desc, id desc"
    _check_company_auto = True

    name = fields.Char(compute="_compute_name", store=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    is_size = fields.Boolean(string="Standard Size")
    size = fields.Char(help="For example S, M, L or 40.")
    client_id = fields.Many2one("tailor.client", string="Person", check_company=True, index=True, ondelete="cascade")
    type_id = fields.Many2one("tailor.garment.type", string="Garment", required=True, check_company=True, ondelete="restrict", index=True)
    date = fields.Date(required=True, default=lambda self: compat.today(self))
    unit = fields.Selection(UNITS, required=True, default=lambda self: self.env["tailor.branch"]._get().unit)
    taken_by_id = fields.Many2one("tailor.staff", string="Taken By", check_company=True)
    note = fields.Text(help="Posture, fit and anything a number can't say.")
    line_ids = fields.One2many("tailor.measure.line", "set_id", string="Values", copy=True, compute="_compute_line_ids", store=True, readonly=False, precompute=True)
    garment_ids = fields.One2many("tailor.garment", "set_id", string="Used For")
    locked = fields.Boolean(compute="_compute_locked", compute_sudo=True)
    missing = fields.Integer(string="Not Measured", compute="_compute_missing")
    previous_id = fields.Many2one("tailor.measure.set", compute="_compute_previous_id")
    history = fields.Html(string="Over Time", compute="_compute_history", sanitize=False)

    @api.depends("client_id.name", "type_id.name", "date", "is_size", "size")
    def _compute_name(self):
        for rec in self:
            who = self.env._("Size %s", rec.size or "") if rec.is_size else rec.client_id.name or ""
            rec.name = ", ".join(filter(None, [who, rec.type_id.name, False if rec.is_size or not rec.date else format_date(self.env, rec.date)]))

    @api.depends("type_id")
    def _compute_line_ids(self):
        """A new set starts with the template of its garment. Values already typed stay."""
        for rec in self:
            have = {line.field_id: line for line in rec.line_ids}
            wanted = rec.type_id.measure_ids.field_id
            commands = [(2, line.id) if line._origin else (3, line.id) for field, line in have.items() if field not in wanted and not line.value]
            commands += [(0, 0, {"field_id": m.field_id.id, "sequence": m.sequence}) for m in rec.type_id.measure_ids if m.field_id not in have]
            rec.line_ids = commands if commands else rec.line_ids

    @api.depends("garment_ids.state")
    def _compute_locked(self):
        for rec in self:
            rec.locked = any(g.state in ("work", "ready", "delivered", "refunded") for g in rec.garment_ids)

    @api.depends("line_ids.value", "type_id")
    def _compute_missing(self):
        for rec in self:
            needed = rec.type_id.measure_ids.filtered("required").field_id
            rec.missing = len(needed - rec.line_ids.filtered("value").field_id)

    @api.depends("client_id", "type_id", "date")
    def _compute_previous_id(self):
        for rec in self:
            older = rec.client_id.set_ids.filtered(lambda s: s.type_id == rec.type_id and s._origin != rec._origin and rec.date and s.date <= rec.date
                                                   and (s.date < rec.date or not rec._origin or s._origin.id < rec._origin.id)) if not rec.is_size else rec.browse()
            rec.previous_id = older._origin.sorted(lambda s: (s.date, s.id), reverse=True)[:1]

    @api.depends("line_ids.value", "client_id", "type_id", "unit")
    def _compute_history(self):
        """The last sets of this person and garment next to each other, in one unit, changes in bold."""
        for rec in self:
            sets = rec.client_id.set_ids.filtered(lambda s: s.type_id == rec.type_id)._origin.sorted(lambda s: (s.date, s.id))[-5:] if rec.client_id else rec.browse()
            if len(sets) < 2:
                rec.history = False
                continue
            values = {s: {line.field_id: convert(line.value, s.unit, rec.unit) for line in s.line_ids} for s in sets}
            rows, order = [], []
            for s in reversed(sets):
                order += [line.field_id for line in s.line_ids.sorted("sequence") if line.field_id not in order]
            for field in order:
                cells, before = [], None
                for s in sets:
                    value = values[s].get(field) or 0.0
                    changed = before is not None and before and value and abs(before - value) > 0.06
                    cells.append(Markup("<td class='text-end%s'>%s%s</td>") % (
                        " fw-bold" if changed else "", show(value, rec.unit), " (%+g)" % round(value - before, 2) if changed else ""))
                    before = value or before
                rows.append(Markup("<tr><td>%s</td>%s</tr>") % (field.name, Markup("").join(cells)))
            head = Markup("").join(Markup("<th class='text-end'>%s</th>") % format_date(self.env, s.date) for s in sets)
            rec.history = Markup("<table class='table table-sm mb-0'><thead><tr><th>%s</th>%s</tr></thead><tbody>%s</tbody></table>") % (
                self.env._("Measurement"), head, Markup("").join(rows))

    @api.constrains("is_size", "size", "client_id", "type_id")
    def _check_whose(self):
        for rec in self:
            if rec.is_size and (rec.client_id or not rec.size):
                raise ValidationError(self.env._("A standard size has a name such as M or 40, and no person."))
            if not rec.is_size and not rec.client_id:
                raise ValidationError(self.env._("Choose the person who was measured."))

    def write(self, vals):
        if {"client_id", "type_id", "unit", "line_ids", "is_size", "size", "date"} & set(vals):
            self._check_unlocked()
        return super().write(vals)

    def _check_unlocked(self):
        for rec in self:
            if rec.locked and not rec.is_size:
                raise UserError(self.env._("%s is used by a garment in work. Press Copy to Today, change the copy and choose it on the garment.", rec.name))

    @api.ondelete(at_uninstall=False)
    def _unlink_except_used(self):
        if any(rec.garment_ids for rec in self):
            raise UserError(self.env._("These measurements belong to a garment and can't be deleted."))

    def _text(self):
        """All values in one line, for slips."""
        self.ensure_one()
        return ", ".join("%s %s" % (line.field_id.name, show(line.value, self.unit)) for line in self.line_ids if line.value)

    def action_copy(self):
        self.ensure_one()
        new = self.copy({"date": compat.today(self)})
        return {"type": "ir.actions.act_window", "name": new.name, "res_model": self._name, "view_mode": "form", "res_id": new.id}

    def action_convert(self):
        """Turn a set from inches into centimetres, or back."""
        for rec in self:
            rec._check_unlocked()
            unit = "cm" if rec.unit == "in" else "in"
            for line in rec.line_ids:
                line.value = convert(line.value, rec.unit, unit)
            rec.unit = unit

    def action_print(self):
        return self.env.ref("scidecs_tailoring.report_measures").report_action(self)


class TailorMeasureLine(models.Model):
    _name = "tailor.measure.line"
    _description = "Measured Value"
    _order = "set_id, sequence, id"

    set_id = fields.Many2one("tailor.measure.set", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="set_id.company_id", store=True, index=True)
    sequence = fields.Integer(default=10)
    field_id = fields.Many2one("tailor.measure.field", string="Measurement", required=True, ondelete="restrict", domain="[('company_id', '=', company_id)]")
    hint = fields.Char(related="field_id.hint")
    value = fields.Float(digits=(16, 3))
    shown = fields.Char(string="On the Tape", compute="_compute_shown")
    before = fields.Char(string="Last Time", compute="_compute_before")
    note = fields.Char()

    compat.sql_constraints(locals(), ("field_uniq", "unique(set_id, field_id)", "A measurement is on this set twice."), (
        "positive", "CHECK(value >= 0)", "Measurements can't be negative."))

    @api.depends("value", "set_id.unit")
    def _compute_shown(self):
        for line in self:
            line.shown = show(line.value, line.set_id.unit)

    @api.depends("set_id.previous_id", "set_id.unit", "field_id")
    def _compute_before(self):
        for line in self:
            old = line.set_id.previous_id.line_ids.filtered(lambda l: l.field_id == line.field_id._origin)[:1]
            line.before = show(convert(old.value, old.set_id.unit, line.set_id.unit), line.set_id.unit) if old.value else ""

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines.set_id._check_unlocked()
        return lines

    def write(self, vals):
        self.set_id._check_unlocked()
        return super().write(vals)

    def unlink(self):
        self.set_id._check_unlocked()
        return super().unlink()
