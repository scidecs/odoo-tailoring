# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError
from odoo.tools.misc import format_date

from . import compat
from .tailor_branch import COUNTER, MANAGER


class TailorToday(models.AbstractModel):
    """Data for the first screen of the app."""
    _name = "tailor.today"
    _description = "Today at the Shop"

    @api.model
    def get_data(self, branch_id=False):
        counter = self.env.user.has_group(COUNTER)
        branches = self.env["tailor.branch"].search([("company_id", "=", self.env.company.id)])
        branch = branches.filtered(lambda b: b.id == branch_id) or branches[:1]
        if not branch:
            return {"empty": True}
        day, stats, trials, due = branch._today(), [], [], []
        Garment = self.env["tailor.garment"]
        if counter:
            for key, label in (("late", self.env._("late")), ("trials", self.env._("trials today")), ("due", self.env._("promised today")), ("ready", self.env._("ready to hand over")),
                               ("out", self.env._("late from outside")), ("bare", self.env._("without measurements"))):
                model = self._list(key, branch)[0]
                stats.append({"key": key, "label": label, "count": self.env[model].search_count(self._list(key, branch)[2]), "bad": key in ("late", "out")})
            trials = [{"id": t.id, "garment_id": t.garment_id.id, "code": t.garment_id.code, "what": t.garment_id._short(), "who": (t.person_id or t.client_id).name, "phone": bool(t.phone),
                       "stage": t.garment_id.stage_id.name, "ready": t.garment_id.stage_kind == "trial", "old": format_date(self.env, t.date) if t.date < day else ""}
                      for t in self.env["tailor.trial"].search(self._list("trials", branch)[2], order="date, id", limit=30)]
            soon = Garment.search([("branch_id", "=", branch.id), ("state", "=", "work"), ("promised_date", "<=", day + timedelta(days=3))], limit=30)
            due = [self._garment(g, day) for g in soon]
        mine = self.env["tailor.task"].search([("staff_id.user_id", "=", self.env.user.id), ("state", "!=", "done"), ("garment_state", "in", ("work", "ready"))], limit=60)
        mine = mine.sorted(lambda t: (not t.turn, not t.urgent, t.due_date or t.promised_date or day))
        return {
            "empty": False, "counter": counter, "manager": self.env.user.has_group(MANAGER), "branch_id": branch.id, "branches": [{"id": b.id, "name": b.name} for b in branches],
            "has_types": bool(self.env["tailor.garment.type"].search_count([], limit=1)), "stats": stats, "trials": trials, "due": due,
            "mine": [{"id": t.id, "garment_id": t.garment_id.id, "code": t.garment_id.code, "what": t.garment_id._short(), "stage": t.stage_id.name, "todo": t.todo or "", "pieces": t.quantity,
                      "state": t.state, "turn": t.turn, "urgent": t.urgent, "late": t.late, "date": format_date(self.env, t.due_date or t.promised_date) if t.due_date or t.promised_date else ""} for t in mine]}

    @api.model
    def _garment(self, g, day):
        return {"id": g.id, "order_id": g.order_id.id, "code": g.code or "", "what": g._short(), "client": g.client_id.name, "order": g.order_id.name, "stage": g.stage_id.name or dict(
            g._fields["state"]._description_selection(self.env))[g.state], "kind": g.stage_kind or "", "state": g.state, "staff": g.staff_id.name or "", "urgent": g.urgent, "late": g.late,
            "date": format_date(self.env, g.promised_date) if g.promised_date else ""}

    @api.model
    def _list(self, key, branch):
        """(model, title, domain) behind each number."""
        today = fields.Date.to_string(branch._today())
        here = [("branch_id", "=", branch.id)]
        return {
            "late": ("tailor.garment", self.env._("Late"), here + [("state", "=", "work"), ("promised_date", "<", today)]),
            "trials": ("tailor.trial", self.env._("Trials Today"), here + [("state", "=", "planned"), ("date", "<=", today), ("garment_id.state", "in", ("work", "ready"))]),
            "due": ("tailor.garment", self.env._("Promised Today"), here + [("state", "in", ("work", "ready")), ("promised_date", "=", today)]),
            "ready": ("tailor.garment", self.env._("Ready to Hand Over"), here + [("state", "=", "ready")]),
            "out": ("tailor.jobwork", self.env._("Late From Outside"), here + [("state", "!=", "back"), ("due_date", "<", today)]),
            "bare": ("tailor.garment", self.env._("Without Measurements"), here + [("state", "=", "work"), ("set_missing", "=", True)])}[key]

    @api.model
    def open_list(self, key, branch_id):
        model, name, domain = self._list(key, self.env["tailor.branch"].browse(branch_id))
        return {"type": "ir.actions.act_window", "name": name, "res_model": model, "views": [[False, "list"], [False, "form"]], "domain": domain}

    @api.model
    def find(self, text):
        """A scanned tag gives one garment; typed text gives garments and customers."""
        text = (text or "").strip()
        if len(text) < 2:
            return {"garments": [], "clients": []}
        Garment, company = self.env["tailor.garment"], [("company_id", "=", self.env.company.id)]
        found = Garment.search(company + [("code", "=ilike", text)], limit=1)
        clients = self.env["tailor.client"]
        if not found:
            like = ["|", ("code", "ilike", text), ("person_id.name", "ilike", text)]  # the tag number starts with the order number
            if self.env.user.has_group(COUNTER):
                like = ["|", "|", "|", ("order_id.name", "ilike", text), ("client_id.name", "ilike", text), ("client_id.phone", "ilike", text)] + like
            found = Garment.search(company + [("state", "in", ("draft", "work", "ready"))] + like, limit=12) or Garment.search(company + like, limit=6, order="id desc")
            if self.env.user.has_group(COUNTER):
                clients = clients.search(company + [("parent_id", "=", False), "|", ("name", "ilike", text), ("phone", "ilike", text)], limit=5)
        return {"garments": [dict(self._garment(g, False), balance=g.order_id.branch_id._money(g.order_id.balance) if self.env.user.has_group(COUNTER) and g.order_id.balance else "") for g in found],
                "clients": [{"id": c.id, "name": c.name, "phone": c.phone or "", "company": c.kind == "company", "owes": self.env["tailor.branch"]._get()._money(c.owes) if c.owes > 0 else ""} for c in clients]}

    @api.model
    def task(self, task_id, what):
        """Start or Done from the list of a tailor. May answer with a small question to open."""
        if what not in ("start", "done"):
            raise AccessError(self.env._("Unknown step."))
        task = self.env["tailor.task"].browse(task_id)
        compat.check_access(task, "read")
        action = task.action_start() if what == "start" else task.action_done()
        return action if isinstance(action, dict) and action.get("type") == "ir.actions.act_window" else False

    @api.model
    def load_starter(self):
        if not self.env.user.has_group(MANAGER):
            raise AccessError(self.env._("Only a manager can load the starter list."))
        return len(self.env["tailor.garment.type"]._load_starter())
