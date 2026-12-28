# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import TailorCommon


@tagged("post_install", "-at_install")
class TestWorkshop(TailorCommon):

    def give(self, garments, stage, staff, user=None, **vals):
        env = self.env(user=user or self.desk)
        return env["tailor.give"].create(dict({"garment_ids": [(6, 0, garments.ids)], "stage_id": self.stages[stage].id, "staff_id": staff.id, "company_id": self.company.id}, **vals)).action_give()

    def problem(self, garment, what="Fix it", user=None, **vals):
        return self.env(user=user or self.desk)["tailor.problem"].create(dict({"garment_id": garment.id, "what": what}, **vals)).action_save()

    def test_steps(self):
        """T16, T19: the garment moves on when a step is done."""
        garment = self.order(self.shirt).garment_ids
        self.assertEqual((garment.stage_id.name, len(garment.task_ids)), ("Cutting", 3))
        tasks = {t.stage_id.name: t for t in garment.task_ids}
        self.assertTrue(tasks["Cutting"].turn)
        self.assertFalse(tasks["Stitching"].turn)
        tasks["Cutting"].action_done()
        self.assertEqual(garment.stage_id.name, "Stitching")
        self.work(garment)
        self.assertEqual((garment.state, garment.stage_id.kind, garment.ready_date), ("ready", "ready", self.today))
        with self.assertRaises(UserError):
            tasks["Cutting"].action_done()

    def test_give_many(self):
        """T18: one step of many garments to one person, also part of a line."""
        garments = self.order(self.shirt, self.shirt, {"type_id": self.shirt.id, "quantity": 10}).garment_ids
        self.give(garments, "Stitching", self.asha)
        self.assertEqual(garments.task_ids.filtered(lambda t: t.stage_id.name == "Stitching").staff_id, self.asha)
        lot = garments.filtered(lambda g: g.quantity == 10)
        self.give(lot, "Finishing", self.ravi, quantity=6)
        self.give(lot, "Finishing", self.asha, quantity=4)
        parts = lot.task_ids.filtered(lambda t: t.stage_id.name == "Finishing")
        self.assertEqual({t.staff_id: t.quantity for t in parts}, {self.ravi: 6, self.asha: 4})
        with self.assertRaises(ValidationError):
            self.zari.stage_ids = self.stages["Embroidery"]
            self.give(garments, "Stitching", self.zari)

    def test_sent_out(self):
        """T20: a slip for the embroiderer, late list, returned one by one; the step is added where it is missing."""
        garments = self.order(self.shirt, self.shirt).garment_ids
        self.work(garments[0], "Cutting")
        self.work(garments[1], "Cutting")
        action = self.give(garments, "Embroidery", self.zari, due_date=self.today - timedelta(days=1))
        slip = self.env["tailor.jobwork"].browse(action["res_id"])
        self.assertEqual((slip.state, slip.piece_count, slip.late), ("out", 2, True))
        self.assertEqual(garments.stage_id.name, "Embroidery" if self.stages["Embroidery"].sequence < self.stages["Stitching"].sequence else "Stitching")
        slip.task_ids[0].with_user(self.desk).action_done()
        self.assertEqual((slip.state, slip.back_count), ("part", 1))
        slip.with_user(self.desk).action_all_back()
        self.assertEqual((slip.state, slip.late), ("back", False))
        with self.assertRaises(UserError):
            slip.unlink()

    def test_drag(self):
        """T21: dragging forward finishes steps, dragging back opens them and takes the pay back."""
        self.asha.plan_id = self.env["tailor.pay.plan"].create({"name": "P", "rate_ids": [(0, 0, {"value": 50})]})
        garment = self.order(self.shirt, user=self.desk).garment_ids
        self.give(garment, "Stitching", self.asha)
        garment.stage_id = self.stages["Finishing"]
        self.assertEqual(sum(self.env["tailor.earning"].search([("garment_id", "=", garment.id)]).mapped("amount")), 50)
        garment.stage_id = self.stages["Stitching"]
        self.assertEqual(garment.stage_id.name, "Stitching")
        self.assertFalse(self.env["tailor.earning"].search([("garment_id", "=", garment.id)]))
        ready = self.env["tailor.stage"]._special("ready", self.company)
        garment.stage_id = ready
        self.assertEqual(garment.state, "ready")
        for kind in ("delivered", "alteration"):
            with self.assertRaises(UserError):
                garment.stage_id = self.env["tailor.stage"]._special(kind, self.company)
        with self.assertRaises(AccessError):
            garment.with_user(self.worker).stage_id = self.stages["Cutting"]

    def test_drag_over_trial(self):
        garment = self.order(self.suit, user=self.desk).garment_ids
        with self.assertRaises(UserError):
            garment.stage_id = self.stages["Finishing"]
        garment.stage_id = self.stages["Trial"]
        self.assertEqual(garment.stage_kind, "trial")

    def test_trial(self):
        """T23: something to change, a second trial, then it fits."""
        garment = self.order(self.suit, user=self.desk).garment_ids
        self.work(garment, "Cutting", "Stitching")
        self.assertEqual(garment.stage_kind, "trial")
        context = garment.action_trial()["context"]
        Result = self.env(user=self.desk)["tailor.trial.result"].with_context(**context)
        with self.assertRaises(UserError):
            Result.create({"result": "change"}).action_save()
        Result.create({"result": "change", "what": "Waist looser", "staff_id": self.asha.id, "again": self.soon}).action_save()
        self.assertEqual((garment.stage_kind, garment.staff_id, garment.rework_count, garment.trial_date), ("alteration", self.asha, 1, self.soon))
        self.assertEqual(garment.task_ids.filtered(lambda t: t.kind == "alteration").with_user(self.worker).todo, "Waist looser")
        self.work(garment, "Alteration")
        self.assertEqual(garment.stage_kind, "trial")
        with self.assertRaises(UserError):
            Result.create({"result": "ok"}).action_save()  # already recorded
        self.env(user=self.desk)["tailor.trial.result"].with_context(**garment.action_trial()["context"]).create({"result": "ok"}).action_save()
        self.assertEqual(garment.stage_id.name, "Finishing")
        self.work(garment)
        self.assertEqual((garment.state, garment.order_id.amount_total), ("ready", 5900))

    def test_repeat_alterations(self):
        """T24: the third alteration can be seen."""
        garment = self.order(self.shirt).garment_ids
        for _i in range(3):
            self.make(garment)
            self.problem(garment, reason="trial" if "trial" in dict(self.env["tailor.rework"]._fields["reason"].selection) else "mistake")
        self.assertEqual((garment.rework_count, garment.state), (3, "work"))

    def test_came_back(self):
        """T25: too tight after two weeks: altered free, handed over again without a second bill."""
        order = self.order(self.shirt)
        garment = order.garment_ids
        self.make(garment)
        order._deliver(garment, self.env["tailor.order.line"])
        self.pay(order)
        self.problem(garment, "Let out the waist")
        self.assertEqual((garment.state, garment.came_back, order.state, order.balance), ("work", True, "part", 0))
        self.make(garment)
        again = order._deliver(garment, self.env["tailor.order.line"])
        self.assertEqual((again.amount_total, again.invoice_id.id, again.piece_count, order.state, order.amount_total), (0, False, 1, "done", 1180))

    def test_charged_alteration(self):
        """T26: the customer wants another style: on the next bill."""
        order = self.order(self.shirt)
        garment = order.garment_ids
        self.branch.charge_tax_ids = self.tax18
        self.make(garment)
        order._deliver(garment, self.env["tailor.order.line"])
        self.pay(order)
        self.problem(garment, "Mandarin collar", charge=200)
        self.assertEqual((order.balance, order.amount_total), (236, 1416))
        self.make(garment)
        again = order._deliver(garment, self.env["tailor.order.line"])
        self.assertEqual((again.amount_total, again.invoice_id.amount_total, order.balance), (236, 236, 236))

    def test_some_pieces_come_back(self):
        order = self.order({"type_id": self.shirt.id, "quantity": 10})
        garment = order.garment_ids
        self.make(garment)
        order._deliver(garment, self.env["tailor.order.line"])
        self.problem(garment, "Buttons loose", quantity=3)
        back = order.garment_ids - garment
        self.assertEqual((garment.quantity, garment.state, back.quantity, back.state, back.billed), (7, "delivered", 3, "work", True))
        self.assertEqual((order.amount_total, order.state), (11800, "part"))
        self.make(back)
        order._deliver(back, self.env["tailor.order.line"])
        self.assertEqual((order.state, order.amount_total), ("done", 11800))

    def test_mistake_and_pay(self):
        """T27: done again without pay, and money off the person who made the mistake, by a manager only."""
        self.asha.plan_id = self.ravi.plan_id = self.env["tailor.pay.plan"].create({"name": "P", "rate_ids": [(0, 0, {"value": 50})]})
        garment = self.order(self.shirt).garment_ids
        self.work(garment, "Cutting", "Stitching", staff=self.asha)
        for vals in ({"pay": "none"}, {"deduct": 20, "fault_id": self.asha.id}):
            with self.assertRaises(UserError):
                self.problem(garment, **vals)
        self.problem(garment, user=self.boss, stage_ids=[(6, 0, self.stages["Stitching"].ids)], staff_id=self.ravi.id, pay="none", fault_id=self.asha.id, deduct=20)
        self.assertEqual(garment.stage_id.name, "Stitching")
        self.work(garment, "Stitching")
        Earning = self.env["tailor.earning"]
        self.assertEqual(sum(Earning.search([("staff_id", "=", self.asha.id)]).mapped("amount")), 80)
        self.assertEqual(sum(Earning.search([("staff_id", "=", self.ravi.id)]).mapped("amount")), 0)

    def test_burn(self):
        """T28: iron burn: everything again with new fabric; the customer's price does not change."""
        order = self.order({"type_id": self.shirt.id, "fabric_from": "stock", "fabric_id": self.fabric.id})
        garment = order.garment_ids
        self.work(garment, "Cutting", "Stitching")
        total = order.amount_total
        self.problem(garment, "Burnt, make again", reason="damage", lost_metres=2)
        self.assertEqual((garment.stage_id.name, garment.fabric_used, garment.fabric_diff, order.amount_total), ("Cutting", 4, 2, total))
        self.assertEqual(self.fabric.with_context(location=self.branch._stock_location().id).qty_available, 46)
        self.make(garment)

    def test_first_screen(self):
        """T17, T22: numbers with a list behind each, and the scanner."""
        late = self.order(self.shirt, date=self.today - timedelta(days=9), promised_date=self.today - timedelta(days=1))
        trial = self.order(self.suit, trial_date=self.today)
        Today = self.env(user=self.desk)["tailor.today"]
        data = Today.get_data(self.branch.id)
        stats = {s["key"]: s["count"] for s in data["stats"]}
        self.assertGreaterEqual(stats["late"], 1)
        self.assertGreaterEqual(stats["trials"], 1)
        for key, count in stats.items():
            action = Today.open_list(key, self.branch.id)
            self.assertEqual(self.env[action["res_model"]].search_count(action["domain"]), count)
        self.assertEqual([g["id"] for g in Today.find(late.garment_ids.code.lower())["garments"]], late.garment_ids.ids)
        self.assertIn(trial.garment_ids.id, [g["id"] for g in Today.find(trial.name)["garments"]])
        self.assertIn(self.client.id, [c["id"] for c in Today.find("client one")["clients"]])
        self.assertEqual(Today.find("x"), {"garments": [], "clients": []})
        self.assertEqual(Today.find("nothing like this")["garments"], [])

    def test_own_list(self):
        garment = self.order(self.shirt).garment_ids
        self.give(garment, "Cutting", self.asha)
        Today = self.env(user=self.worker)["tailor.today"]
        data = Today.get_data(self.branch.id)
        self.assertEqual(([m["garment_id"] for m in data["mine"]], data["stats"]), (garment.ids, []))
        self.assertFalse(Today.task(data["mine"][0]["id"], "done"))
        self.assertEqual(garment.stage_id.name, "Stitching")
        other = garment.task_ids.filtered(lambda t: t.stage_id.name == "Stitching")
        with self.assertRaises(AccessError):
            Today.task(other.id, "done")
        with self.assertRaises(AccessError):
            Today.task(other.id, "unlink")

    def test_stage_rules(self):
        ready = self.env["tailor.stage"]._special("ready", self.company)
        with self.assertRaises(UserError):
            ready.unlink()
        with self.assertRaises(UserError):
            ready.active = False
        self.order(self.shirt)
        with self.assertRaises(UserError):
            self.stages["Cutting"].active = False
        with self.assertRaises(ValidationError):
            self.env["tailor.stage"].create({"name": "Second Ready", "kind": "ready"})
