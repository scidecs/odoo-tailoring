#!/usr/bin/env python3
"""Writes the access files of all versions from one list: ir.model.access.csv and ir_rule_data.xml (17 to 19), ir.access.csv (20).

    python3 scripts/make_access.py
"""
import pathlib

SEC = pathlib.Path(__file__).resolve().parent.parent / "scidecs_tailoring" / "security"
G = "scidecs_tailoring.group_tailor_"
MINE = "('%s', '=', user.id)"

# model: (staff, counter, manager, own-work domain or None, company rule)
own = lambda path: "[%s]" % (MINE % path)
G_OWN = "garment_id.task_ids.staff_id.user_id"
MODELS = [
    ("tailor.branch", "r", "r", "crud", None), ("tailor.stage", "r", "r", "crud", None), ("tailor.staff", "r", "r", "crud", None),
    ("tailor.measure.field", "r", "r", "crud", None), ("tailor.garment.type", "r", "r", "crud", None), ("tailor.type.measure", "r", "r", "crud", None),
    ("tailor.type.trim", "r", "r", "crud", None), ("tailor.choice.group", "r", "r", "crud", None), ("tailor.choice", "r", "r", "crud", None),
    ("tailor.client", "r", "cru", "crud", own("worn_ids.task_ids.staff_id.user_id")),
    ("tailor.measure.set", "r", "crud", "crud", "['|', ('is_size', '=', True), %s]" % (MINE % "garment_ids.task_ids.staff_id.user_id")),
    ("tailor.measure.line", "r", "crud", "crud", "['|', ('set_id.is_size', '=', True), %s]" % (MINE % "set_id.garment_ids.task_ids.staff_id.user_id")),
    ("tailor.cloth", "r", "crud", "crud", own("garment_ids.task_ids.staff_id.user_id")),
    ("tailor.order", "", "crud", "crud", None), ("tailor.order.line", "", "crud", "crud", None),
    ("tailor.garment", "r", "crud", "crud", own("task_ids.staff_id.user_id")), ("tailor.garment.design", "r", "crud", "crud", own(G_OWN)),
    ("tailor.garment.photo", "r", "crud", "crud", own(G_OWN)), ("tailor.garment.trim", "r", "crud", "crud", own(G_OWN)),
    ("tailor.task", "r", "crud", "crud", own("staff_id.user_id")), ("tailor.jobwork", "r", "cru", "crud", own("staff_id.user_id")),
    ("tailor.trial", "r", "crud", "crud", own(G_OWN)), ("tailor.rework", "r", "ru", "ru", own(G_OWN)),
    ("tailor.delivery", "", "r", "r", None), ("tailor.delivery.line", "", "r", "r", None),
    ("tailor.pay.plan", "", "", "crud", None), ("tailor.pay.rate", "", "", "crud", None),
    ("tailor.earning", "r", "", "rd", own("staff_id.user_id")),
    ("tailor.pay.statement", "r", "", "crud", "[('staff_id.user_id', '=', user.id), ('state', '!=', 'draft')]"),
    ("tailor.pay.statement.line", "r", "", "crud", "[('statement_id.staff_id.user_id', '=', user.id), ('statement_id.state', '!=', 'draft')]"),
    ("tailor.advance", "r", "", "rd", own("staff_id.user_id")),
]
COUNTER_WIZARDS = ["tailor.payment", "tailor.payment.line", "tailor.deliver", "tailor.deliver.line", "tailor.cancel", "tailor.give", "tailor.trial.result", "tailor.problem", "tailor.bulk", "tailor.bulk.size"]
MANAGER_WIZARDS = ["tailor.refund", "tailor.staff.payment"]
ACCOUNT = [("account.move", "[('tailor_order_id', '!=', False)]"), ("account.move.line", "[('move_id.tailor_order_id', '!=', False)]"), ("account.payment", "[('tailor_order_id', '!=', False)]"), ("account.journal", "")]

ACCOUNT_RULES = """    <record id="rule_account_move_tailor_only" model="ir.rule">
        <field name="name">account.move: tailoring orders only</field>
        <field name="model_id" ref="account.model_account_move"/>
        <field name="domain_force">[('tailor_order_id', '!=', False)]</field>
        <field name="groups" eval="[(4, ref('scidecs_tailoring.group_tailor_counter'))]"/>
        <field name="perm_write" eval="False"/>
        <field name="perm_create" eval="False"/>
        <field name="perm_unlink" eval="False"/>
    </record>
    <record id="rule_account_move_line_tailor_only" model="ir.rule">
        <field name="name">account.move.line: tailoring orders only</field>
        <field name="model_id" ref="account.model_account_move_line"/>
        <field name="domain_force">[('move_id.tailor_order_id', '!=', False)]</field>
        <field name="groups" eval="[(4, ref('scidecs_tailoring.group_tailor_counter'))]"/>
        <field name="perm_write" eval="False"/>
        <field name="perm_create" eval="False"/>
        <field name="perm_unlink" eval="False"/>
    </record>
    <record id="rule_account_payment_tailor_only" model="ir.rule">
        <field name="name">account.payment: tailoring orders only</field>
        <field name="model_id" ref="account.model_account_payment"/>
        <field name="domain_force">[('tailor_order_id', '!=', False)]</field>
        <field name="groups" eval="[(4, ref('scidecs_tailoring.group_tailor_counter'))]"/>
        <field name="perm_write" eval="False"/>
        <field name="perm_create" eval="False"/>
        <field name="perm_unlink" eval="False"/>
    </record>
    <!-- Odoo has no such rule of its own for payments: without it the counter rule above would also limit
         accountants and administrators. Odoo does have them for account.move and account.move.line. -->
    <record id="rule_account_payment_accounting_all" model="ir.rule">
        <field name="name">account.payment: all for accounting roles</field>
        <field name="model_id" ref="account.model_account_payment"/>
        <field name="domain_force">[(1, '=', 1)]</field>
        <field name="groups" eval="[(4, ref('account.group_account_invoice')), (4, ref('account.group_account_readonly'))]"/>
        <field name="perm_write" eval="False"/>
        <field name="perm_create" eval="False"/>
        <field name="perm_unlink" eval="False"/>
    </record>"""

old, new, rules = ["id,name,model_id:id,group_id:id,perm_read,perm_write,perm_create,perm_unlink"], ["id,name,model_id,group_id/id,operation,domain"], []


def access(ident, model, group, ops, domain="", prefix="", old_too=True):
    key = model.replace(".", "_")
    if old_too:
        old.append("%s,%s,%smodel_%s,%s,%s" % (ident, model, prefix, key, group, ",".join("1" if o in ops else "0" for o in "rucd")))
    new.append("%s,%s,%s,%s,%s,%s" % (ident, model, model, group, "".join(o for o in "crud" if o in ops), '"%s"' % domain if domain else ""))


def rule(ident, model, name, domain, group=None):
    rules.append('''    <record id="%s" model="ir.rule">
        <field name="name">%s: %s</field>
        <field name="model_id" ref="model_%s"/>
        <field name="domain_force">%s</field>%s
    </record>''' % (ident, model, name, model.replace(".", "_"), domain, '\n        <field name="groups" eval="[(4, ref(\'%s\'))]"/>' % group if group else ""))


access("access_tailor_usage_settings_system", "tailor.usage.settings", "base.group_system", "crud")
for model, staff, counter, manager, mine in MODELS:
    key = model.replace(".", "_")
    if staff:
        access("access_%s_staff" % key, model, G + "staff", staff, mine or "")
    if counter and counter != staff or (counter and mine):
        access("access_%s_counter" % key, model, G + "counter", counter)
    if manager != counter:
        access("access_%s_manager" % key, model, G + "manager", manager)
    rule("rule_%s_company" % key, model, "own companies", "[('company_id', 'in', company_ids)]")
    new.append('rule_%s_company,%s company,%s,,crud,"[(\'company_id\', \'in\', company_ids)]"' % (key, model, model))
    if mine:
        rule("rule_%s_own" % key, model, "own work", mine, G + "staff")
        rule("rule_%s_all" % key, model, "all", "[(1, '=', 1)]", G + ("counter" if counter else "manager"))
access("access_tailor_cut_staff", "tailor.cut", G + "staff", "cru")
for model in COUNTER_WIZARDS:
    access("access_%s_counter" % model.replace(".", "_"), model, G + "counter", "crud")
for model in MANAGER_WIZARDS:
    access("access_%s_manager" % model.replace(".", "_"), model, G + "manager", "crud")
for model, domain in ACCOUNT:
    access("access_%s_tailor" % model.replace(".", "_"), model, G + "counter", "r", domain, prefix="account.")
(SEC / "ir.model.access.csv").write_text("\n".join(old) + "\n")
(SEC / "ir.access.csv").write_text("\n".join(new) + "\n")
(SEC / "ir_rule_data.xml").write_text('<?xml version="1.0" encoding="utf-8"?>\n<odoo>\n%s\n</odoo>\n' % "\n".join(rules + [ACCOUNT_RULES]))
