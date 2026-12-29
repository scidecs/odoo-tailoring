# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from ..models.tailor_measure import convert, show
from .common import TailorCommon


@tagged("post_install", "-at_install")
class TestMeasures(TailorCommon):

    def test_family(self):
        """T1: one customer pays, the family has its own measurements; one level only."""
        self.assertEqual(self.client.member_ids, self.child)
        self.measure(self.child, chest=26)
        order = self.order({"type_id": self.shirt.id, "person_id": self.child.id}, self.shirt)
        first, second = order.garment_ids.sorted("id")
        self.assertEqual(first.set_id.client_id, self.child)
        self.assertEqual((second.person_id, second.set_missing), (self.client, True))
        with self.assertRaises(ValidationError):
            self.env["tailor.client"].create({"name": "Grandchild", "parent_id": self.child.id})
        with self.assertRaises(ValidationError):
            self.order({"type_id": self.shirt.id, "person_id": self.school.id})

    def test_template(self):
        """T2: the list to measure comes from the garment, and changes with it."""
        rec = self.measure()
        self.assertEqual(rec.line_ids.field_id, self.chest | self.waist)
        rec.line_ids[0].value = 0
        self.assertEqual(rec.missing, 1)
        neck = self.env["tailor.measure.field"].create({"name": "Test Neck"})
        self.shirt.measure_ids = [(0, 0, {"field_id": neck.id})]
        self.assertIn(neck, self.measure().line_ids.field_id)

    def test_units(self):
        """T3: inches by eighths, conversion there and back."""
        self.assertEqual([show(v, "in") for v in (15.5, 16.125, 0.75, 40, 0, 15.3)], ["15 1/2", "16 1/8", "3/4", "40", "-", "15.3"])
        self.assertEqual(show(39.4, "cm"), "39.4")
        self.assertEqual((convert(40, "in", "cm"), convert(101.6, "cm", "in"), convert(0, "in", "cm")), (101.6, 40, 0))
        rec = self.measure(chest=15.5)
        rec.action_convert()
        self.assertEqual((rec.unit, rec.line_ids[0].value), ("cm", 39.4))
        rec.action_convert()
        self.assertEqual(rec.line_ids[0].value, 15.5)

    def test_copy_and_compare(self):
        """T4: same as last time, but looser at the waist."""
        old = self.measure(date=self.today - timedelta(days=300), waist=32)
        action = old.action_copy()
        new = self.env["tailor.measure.set"].browse(action["res_id"])
        self.assertEqual((new.date, new.previous_id, len(new.line_ids)), (self.today, old, 2))
        waist = new.line_ids.filtered(lambda l: l.field_id == self.waist)
        waist.value = 34
        self.assertEqual(waist.before, "32")
        self.assertIn("(+2)", str(new.history))
        self.assertEqual(self.client._latest_set(self.shirt), new)

    def test_locked(self):
        """T5: measurements of a garment in work can't change; a copy is chosen instead."""
        rec = self.measure()
        garment = self.order(self.shirt, user=self.desk).garment_ids
        self.assertTrue(rec.locked)
        with self.assertRaises(UserError):
            rec.with_user(self.desk).line_ids[0].value = 50
        with self.assertRaises(UserError):
            rec.with_user(self.desk).action_convert()
        with self.assertRaises(UserError):
            rec.unlink()
        new = self.env["tailor.measure.set"].browse(rec.with_user(self.desk).action_copy()["res_id"])
        garment.set_id = new
        self.assertFalse(rec.locked)
        with self.assertRaises(ValidationError):
            garment.set_id = self.measure(garment=self.suit)

    def test_order_without_measurements(self):
        """T6: a warning, not a stop."""
        order = self.order(self.shirt, confirm=False, user=self.desk)
        self.assertIn("No measurements", order.warning)
        order.action_confirm()
        self.assertEqual(order.state, "confirmed")
        # Measured later: a new set can be chosen while in work.
        order.garment_ids.set_id = self.measure()
        self.assertFalse(order.warning)

    def test_sizes(self):
        size = self.env["tailor.measure.set"].create({"is_size": True, "size": "M", "type_id": self.shirt.id})
        with self.assertRaises(ValidationError):
            self.env["tailor.measure.set"].create({"is_size": True, "type_id": self.shirt.id})
        with self.assertRaises(ValidationError):
            self.env["tailor.measure.set"].create({"type_id": self.shirt.id})
        order = self.order({"type_id": self.shirt.id, "set_id": size.id})
        self.assertIn("M", order.garment_ids._short())

    def test_customer_rules(self):
        twin = self.env["tailor.client"].create({"name": "Same Phone", "phone": self.client.phone})
        self.assertEqual(twin.duplicate_count, 1)
        self.order(self.shirt)
        with self.assertRaises(UserError):
            self.client.unlink()
        self.assertIn("wa.me/919000012345", self.client.action_whatsapp()["url"])
        with self.assertRaises(UserError):
            self.school.action_whatsapp()
