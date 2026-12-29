# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.tests import new_test_user

from ..models import compat


class TailorCommon(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.company_data["company"]
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.env.user.write({"company_ids": [(4, cls.company.id)], "company_id": cls.company.id,
                            compat.OWN_GROUPS_FIELD: [(4, cls.env.ref("scidecs_tailoring.group_tailor_manager").id)]})
        env = cls.env
        cls.branch = env["tailor.branch"]._get(cls.company)
        cls.branch.write({"tz": "Asia/Kolkata", "unit": "in", "pay_account_id": cls.company_data["default_account_expense"].id})
        cls.today = cls.branch._today()
        cls.soon = cls.today + timedelta(days=7)
        cls.tax18 = env["account.tax"].create({"name": "T18", "amount": 18, "type_tax_use": "sale", "company_id": cls.company.id})
        cls.tax5 = env["account.tax"].create({"name": "T5", "amount": 5, "type_tax_use": "sale", "company_id": cls.company.id})
        cls.stages = {s.name: s for s in env["tailor.stage"].search([("company_id", "=", cls.company.id)])}
        cls.chest, cls.waist = env["tailor.measure.field"].create([{"name": n, "company_id": cls.company.id} for n in ("Test Chest", "Test Waist")])
        cls.fabric = cls._goods("Cotton", 100, 200, cls.tax5, 50)
        cls.button = cls._goods("Button", 1, 2, cls.tax18, 500)
        cls.tie = cls._goods("Tie", 200, 500, cls.tax18, 10)
        cls.shirt = cls._type("Test Shirt", 1000, ["Cutting", "Stitching", "Finishing"], fabric_metres=2, trim_ids=[(0, 0, {"product_id": cls.button.id, "quantity": 9})])
        cls.suit = cls._type("Test Suit", 5000, ["Cutting", "Stitching", "Trial", "Finishing"], fabric_metres=3, needs_trial=True)
        cls.collar = env["tailor.choice.group"].create({"name": "Collar", "type_id": cls.shirt.id, "choice_ids": [(0, 0, {"name": "Plain"}), (0, 0, {"name": "Special", "price": 100})]})
        cls.plain, cls.special = cls.collar.choice_ids
        cls.client = env["tailor.client"].create({"name": "Client One", "phone": "+91 90000 12345", "company_id": cls.company.id})
        cls.child = env["tailor.client"].create({"name": "Child One", "parent_id": cls.client.id, "relation": "child", "company_id": cls.company.id})
        cls.school = env["tailor.client"].create({"name": "Test School", "kind": "company", "company_id": cls.company.id})
        cls.asha = cls._staff("Asha", "tailor")
        cls.ravi = cls._staff("Ravi", "tailor")
        cls.zari = cls._staff("Zari", "embroiderer", outside=True, phone="+91 90000 55555")
        cls.cash = cls.company_data["default_journal_cash"]
        cls.desk = cls._user("tailor_desk", "counter")
        cls.boss = cls._user("tailor_boss", "manager")
        cls.worker = cls._user("tailor_worker", "staff")
        cls.asha.user_id = cls.worker

    @classmethod
    def _user(cls, login, group):
        return new_test_user(cls.env, login=login, groups="scidecs_tailoring.group_tailor_" + group, company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)])

    @classmethod
    def _goods(cls, name, cost, price, tax, stock):
        product = cls.env["product.product"].create(dict(compat.storable_values(cls.env), name=name, standard_price=cost, list_price=price, taxes_id=[(6, 0, tax.ids)]))
        cls.env["stock.quant"].sudo().with_context(inventory_mode=True).create({"product_id": product.id, "location_id": cls.branch._stock_location().id, "inventory_quantity": stock}).action_apply_inventory()
        return product

    @classmethod
    def _type(cls, name, price, stages, **vals):
        return cls.env["tailor.garment.type"].create(dict({
            "name": name, "price": price, "tax_ids": [(6, 0, cls.tax18.ids)], "company_id": cls.company.id, "stage_ids": [(6, 0, [cls.stages[s].id for s in stages])],
            "measure_ids": [(0, 0, {"field_id": cls.chest.id, "required": True}), (0, 0, {"field_id": cls.waist.id})]}, **vals))

    @classmethod
    def _staff(cls, name, role, **vals):
        return cls.env["tailor.staff"].create(dict({"name": name, "role": role, "company_id": cls.company.id, "branch_id": cls.branch.id}, **vals))

    def measure(self, person=None, garment=None, chest=40, waist=34, **vals):
        rec = self.env["tailor.measure.set"].create(dict({"client_id": (person or self.client).id, "type_id": (garment or self.shirt).id, "company_id": self.company.id}, **vals))
        for line in rec.line_ids:
            line.value = chest if line.field_id == self.chest else waist
        return rec

    def order(self, *garments, client=None, user=None, confirm=True, lines=(), **vals):
        """garments: a type, or a dict with type_id. lines: values of order lines."""
        env = self.env(user=user) if user else self.env
        order = env["tailor.order"].create(dict({
            "client_id": (client or self.client).id, "branch_id": self.branch.id, "promised_date": self.soon,
            "garment_ids": [(0, 0, g if isinstance(g, dict) else {"type_id": g.id}) for g in garments], "line_ids": [(0, 0, l) for l in lines]}, **vals))
        if confirm:
            order.action_confirm()
        return order

    def work(self, garment, *names, staff=None):
        """Finish the open tasks of the garment, all of them or those of the named stages."""
        for task in garment.task_ids.sorted(lambda t: (t.stage_id.sequence, t.id)):
            if task.state != "done" and (not names or task.stage_id.name in names):
                if staff and not task.staff_id:
                    task.staff_id = staff
                task.with_context(tailor_metres_known=True).action_done()

    def make(self, garment, staff=None):
        """Through every stage and trial until ready."""
        for _i in range(12):
            if garment.state != "work":
                return
            trial = garment.trial_ids.filtered(lambda t: t.state == "planned")
            if garment.stage_id.kind == "trial" and trial:
                self.env["tailor.trial.result"].create({"trial_id": trial[:1].id, "result": "ok"}).action_save()
            else:
                self.work(garment, garment.stage_id.name, staff=staff)
        self.assertEqual(garment.state, "ready")

    def pay(self, order, amount=None):
        order._register_payment(order.balance if amount is None else amount, self.cash)
