# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, models

from . import compat


class TailorDemo(models.AbstractModel):
    """Example data, loaded only into databases created with demo data. Every name is invented."""
    _inherit = "tailor.today"

    @api.model
    def _load_demo(self):
        env, company = self.env, self.env.company
        branch = env["tailor.branch"]._get(company)
        branch.write({"phone": "+91 90000 30000"})
        today, day = branch._today(), timedelta(days=1)
        env["tailor.garment.type"]._load_starter()
        types = {t.name: t for t in env["tailor.garment.type"].search([("company_id", "=", company.id)])}
        for name, price in (("Shirt", 650), ("Trousers", 700), ("Suit, 2 Piece", 6500), ("Sherwani", 9000), ("Kurta", 800), ("Blouse", 900), ("Dress", 1800), ("Uniform Set", 950)):
            types[name].price = price
        extra = {"French": 100, "Full": 800, "Peak": 300, "Open with string": 150, "Metal": 250, "Covered in fabric": 200, "Zip": 80}
        for choice in types["Suit, 2 Piece"].group_ids.choice_ids | types["Shirt"].group_ids.choice_ids | types["Blouse"].group_ids.choice_ids | types["Sherwani"].group_ids.choice_ids:
            if choice.name in extra and choice.group_id.name not in ("Sleeve Style",):
                choice.price = extra[choice.name]
        stages = {s.name: s for s in env["tailor.stage"].search([("company_id", "=", company.id)])}

        stock = compat.storable_values(env)
        goods = {n: env["product.product"].create(dict(stock, name=n, standard_price=c, list_price=p)) for n, c, p in (
            ("White Cotton Poplin", 160, 280), ("Navy Wool Suiting", 900, 1500), ("Maroon Silk", 700, 1250), ("Grey Uniform Cloth", 140, 220),
            ("Shirt Buttons", 1, 2), ("Trouser Zip", 6, 12), ("Silk Tie", 250, 599), ("Ready-made Kurta", 700, 1290))}
        metre = env.ref("uom.product_uom_meter", raise_if_not_found=False)
        for name in ("White Cotton Poplin", "Navy Wool Suiting", "Maroon Silk", "Grey Uniform Cloth"):
            if metre:
                goods[name].write({field: metre.id for field in ("uom_id", "uom_po_id") if field in goods[name]._fields})
        self.env["stock.quant"].sudo().with_context(inventory_mode=True).create([
            {"product_id": goods[n].id, "location_id": branch._stock_location().id, "inventory_quantity": q} for n, q in (
                ("White Cotton Poplin", 80), ("Navy Wool Suiting", 40), ("Maroon Silk", 25), ("Grey Uniform Cloth", 300), ("Shirt Buttons", 900), ("Trouser Zip", 150), ("Silk Tie", 20), ("Ready-made Kurta", 12))
        ]).action_apply_inventory()
        types["Shirt"].trim_ids = [(0, 0, {"product_id": goods["Shirt Buttons"].id, "quantity": 9})]
        types["Trousers"].trim_ids = [(0, 0, {"product_id": goods["Trouser Zip"].id, "quantity": 1})]

        piece = env["tailor.pay.plan"].create({"name": "Per Piece", "terms": "piece", "minimum": 9000, "rate_ids": [
            (0, 0, {"type_ids": [(6, 0, types["Shirt"].ids)], "stage_ids": [(6, 0, stages["Stitching"].ids)], "value": 180}),
            (0, 0, {"type_ids": [(6, 0, types["Suit, 2 Piece"].ids)], "stage_ids": [(6, 0, stages["Stitching"].ids)], "value": 1800}),
            (0, 0, {"stage_ids": [(6, 0, stages["Embroidery"].ids)], "pay": "percent", "value": 25}),
            (0, 0, {"stage_ids": [(6, 0, stages["Alteration"].ids)], "value": 60}),
            (0, 0, {"stage_ids": [(6, 0, stages["Stitching"].ids)], "pay": "percent", "value": 28}),
            (0, 0, {"value": 30})]})
        salary = env["tailor.pay.plan"].create({"name": "Salary and Cutting", "terms": "both", "rate_ids": [(0, 0, {"stage_ids": [(6, 0, stages["Cutting"].ids)], "value": 25})]})
        sales = env["tailor.pay.plan"].create({"name": "Counter Salary", "terms": "salary", "sale_percent": 1})
        staff = {}
        for name, role, does, plan, pay, outside in (
                ("Iqbal Master", "master", ("Cutting",), salary, 22000, False), ("Ramesh Pillai", "tailor", ("Stitching", "Alteration", "Finishing"), piece, 0, False),
                ("Salma Khatun", "tailor", ("Stitching", "Alteration", "Finishing"), piece, 0, False), ("Gopal Das", "finisher", ("Finishing",), piece, 0, False),
                ("Zari Works", "embroiderer", ("Embroidery",), piece, 0, True), ("Neha Joshi", "sales", (), sales, 16000, False)):
            staff[name] = env["tailor.staff"].create({
                "name": name, "role": role, "plan_id": plan.id, "salary": pay, "outside": outside, "branch_id": branch.id, "phone": "+91 90000 31%03d" % len(staff),
                "stage_ids": [(6, 0, [stages[s].id for s in does])]})
        stages["Cutting"].staff_id = staff["Iqbal Master"]
        stages["Finishing"].staff_id = staff["Gopal Das"]

        clients = {}
        for i, (name, kind, gender) in enumerate((("Kavita Menon", "person", "female"), ("Arun Bhatt", "person", "male"), ("Farah Siddiqui", "person", "female"), ("Daniel Rozario", "person", "male"),
                                                  ("Lotus Public School", "company", False), ("Harbour View Hotel", "company", False))):
            clients[name] = env["tailor.client"].create({"name": name, "kind": kind, "gender": gender, "phone": "+91 90000 32%03d" % i, "branch_id": branch.id, "pay_later_limit": 50000 if kind == "company" else 0})
        for name, parent, relation, gender in (("Suresh Menon", "Kavita Menon", "spouse", "male"), ("Aditi Menon", "Kavita Menon", "child", "female")):
            clients[name] = env["tailor.client"].create({"name": name, "parent_id": clients[parent].id, "relation": relation, "gender": gender})
        clients["Arun Bhatt"].likes = "Loose at the shoulders, left shoulder slightly lower."

        values = {"Length": 29.5, "Chest": 40, "Shoulder": 17.75, "Sleeve": 24.5, "Waist": 35, "Hip": 40.5, "Neck": 15.5, "Wrist": 8.75, "Upper Arm": 14, "Outside Length": 41, "Inside Leg": 30.5, "Thigh": 23,
                  "Knee": 17, "Bottom": 14.5, "Rise": 26, "Under Bust": 31, "Bust Point": 10, "Front Neck Depth": 7, "Back Neck Depth": 9, "Armhole": 16.5, "Slit": 9, "Flare": 60}

        def measure(who, garment, back=0, shift=0.0, **vals):
            rec = env["tailor.measure.set"].create(dict(vals, client_id=clients[who].id if who else False, type_id=types[garment].id, date=today - back * day, taken_by_id=staff["Iqbal Master"].id))
            for line in rec.line_ids:
                line.value = values[line.field_id.name] + (shift if line.field_id.name in ("Chest", "Waist", "Hip") else 0)
            return rec
        measure("Suresh Menon", "Shirt", 400, -1.5)
        for who, garment in (("Suresh Menon", "Shirt"), ("Suresh Menon", "Trousers"), ("Kavita Menon", "Blouse"), ("Arun Bhatt", "Suit, 2 Piece"), ("Arun Bhatt", "Shirt"), ("Farah Siddiqui", "Dress"), ("Daniel Rozario", "Sherwani")):
            measure(who, garment, 12)
        for i, size in enumerate(("S", "M", "L", "XL")):
            measure(False, "Uniform Set", 30, i * 2 - 4, is_size=True, size=size)

        def order(who, garments, ago=6, ready=6, **vals):
            rec = env["tailor.order"].create(dict({
                "client_id": clients[who].id, "branch_id": branch.id, "date": today - ago * day, "promised_date": today + ready * day, "trial_date": today + (ready - 3) * day,
                "staff_id": staff["Neha Joshi"].id, "garment_ids": [(0, 0, dict(more, type_id=types[t].id, person_id=clients[p].id if p else False)) for t, p, more in garments]}, **vals))
            for garment in rec.garment_ids:
                for line in garment.design_ids:
                    line.choice_id = line.group_id.choice_ids[(garment.sequence + line.id) % len(line.group_id.choice_ids)]
            return rec
        journal = env["account.journal"].search([("type", "in", ("cash", "bank")), ("company_id", "=", company.id)], limit=1)
        fabric = lambda name: {"fabric_from": "stock", "fabric_id": goods[name].id}

        def advance(rec, share=0.5):
            if journal:
                rec._register_payment(company.currency_id.round(rec.amount_total * share), journal)

        def finish(garment, *names):
            for name in names:
                tasks = garment.task_ids.filtered(lambda t: t.stage_id == stages[name] and t.state != "done")
                for task in tasks.filtered(lambda t: not t.staff_id):
                    task.staff_id = {"Stitching": staff["Ramesh Pillai" if garment.id % 2 else "Salma Khatun"], "Embroidery": staff["Zari Works"], "Alteration": staff["Salma Khatun"]}[name]
                tasks.with_context(tailor_metres_known=True).action_done()

        menon = order("Kavita Menon", [("Shirt", "Suresh Menon", fabric("White Cotton Poplin")), ("Shirt", "Suresh Menon", fabric("White Cotton Poplin")), ("Trousers", "Suresh Menon", {}), ("Blouse", "Kavita Menon", dict(fabric("Maroon Silk"), note="Match the border of the saree.")),
                                       ("Dress", "Aditi Menon", {})], 7, 3, trial_date=today + day)
        menon.action_confirm()
        advance(menon)
        shirts = menon.garment_ids.filtered(lambda g: g.type_id == types["Shirt"])
        for garment in shirts:
            finish(garment, "Cutting", "Stitching", "Finishing")
        finish(menon.garment_ids.filtered(lambda g: g.type_id == types["Trousers"]), "Cutting")

        cloth = env["tailor.cloth"].create({"client_id": clients["Arun Bhatt"].id, "description": "Charcoal wool, fine stripe", "date": today - 9 * day, "said": 4, "metres": 3.8, "shelf": "Rack 2"})
        suit = order("Arun Bhatt", [("Suit, 2 Piece", "Arun Bhatt", {"fabric_from": "own", "cloth_id": cloth.id})], 9, 3, urgent=True, trial_date=today)
        suit.action_confirm()
        advance(suit, 0.6)
        suit.garment_ids.fabric_used = 3.4
        finish(suit.garment_ids, "Cutting", "Stitching")

        groom = order("Daniel Rozario", [("Sherwani", "Daniel Rozario", fabric("Maroon Silk"))], 12, 8)
        groom.action_confirm()
        advance(groom)
        finish(groom.garment_ids, "Cutting")
        env["tailor.give"].create({"garment_ids": [(6, 0, groom.garment_ids.ids)], "stage_id": stages["Embroidery"].id, "staff_id": staff["Zari Works"].id, "due_date": today - day, "company_id": company.id}).action_give()
        slip = groom.garment_ids.task_ids.jobwork_id
        slip.date = today - 6 * day
        slip.task_ids.given_date = slip.date

        dress = order("Farah Siddiqui", [("Dress", "Farah Siddiqui", {})], 14, -2, trial_date=today - 5 * day)
        dress.action_confirm()
        finish(dress.garment_ids, "Cutting", "Stitching")
        env["tailor.trial.result"].create({"trial_id": dress.garment_ids.trial_ids[:1].id, "result": "change", "what": "Waist 1 inch looser, hem 2 cm shorter", "staff_id": staff["Salma Khatun"].id, "again": today}).action_save()

        school = order("Lotus Public School", [], 10, 12, kind="bulk")
        env["tailor.bulk"].create({"order_id": school.id, "type_ids": [(6, 0, types["Uniform Set"].ids)], "how": "size", "fabric_from": "stock", "fabric_id": goods["Grey Uniform Cloth"].id,
                                   "size_line_ids": [(0, 0, {"size": s, "quantity": q}) for s, q in (("S", 15), ("M", 25), ("L", 14), ("XL", 6))]}).action_add()
        school.action_confirm()
        small = school.garment_ids[:1]
        finish(small, "Cutting", "Stitching", "Finishing")
        school.garment_ids[1:2].fabric_used = 61
        finish(school.garment_ids[1:2], "Cutting")
        school._deliver(small, env["tailor.order.line"], "School office")

        done = order("Arun Bhatt", [("Shirt", "Arun Bhatt", fabric("White Cotton Poplin"))], 20, -6)
        done.action_confirm()
        finish(done.garment_ids, "Cutting", "Stitching", "Finishing")
        done._deliver(done.garment_ids, env["tailor.order.line"])
        if journal:
            done._register_payment(done.balance, journal)

        sale = env["tailor.order"].create({"client_id": clients["Farah Siddiqui"].id, "branch_id": branch.id, "kind": "counter", "line_ids": [(0, 0, {"product_id": goods["Silk Tie"].id, "quantity": 2})]})
        sale.action_confirm()
        sale._deliver(env["tailor.garment"], sale.line_ids)
        if journal:
            sale._register_payment(sale.balance, journal)

        month = env["tailor.pay.statement"].create({"staff_id": staff["Ramesh Pillai"].id, "date_from": today.replace(day=1), "date_to": (today.replace(day=1) + 32 * day).replace(day=1) - day})
        month.action_calculate()
