# -*- coding: utf-8 -*-
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import TransactionCase, tagged
from odoo.tools.convert import convert_file


@tagged("post_install", "-at_install")
class TestDemo(TransactionCase):
    """The demo shop loads, whatever the hour, and the starter list fills an empty shop."""

    def setUp(self):
        super().setUp()
        if self.env["tailor.order"].search_count([]):
            self.skipTest("Needs an empty shop.")

    def _load(self, hours=0):
        now = fields.Datetime.now() + timedelta(hours=hours)
        with patch.object(type(self.env["tailor.branch"]), "_now", lambda branch: now):
            convert_file(self.env, "scidecs_tailoring", "demo/tailor_demo.xml", {}, "init", noupdate=True)
            data = self.env["tailor.today"].get_data()
            self.assertTrue(self.env["tailor.jobwork"].search([]).filtered("late"))
        self.assertTrue(data)
        self.assertGreaterEqual(self.env["tailor.order"].search_count([]), 6)

    def test_demo(self):
        self._load()

    def test_demo_other_hour(self):
        self._load(11)

    def test_starter(self):
        self.env["tailor.garment.type"].search([]).unlink()
        self.assertTrue(self.env["tailor.today"].load_starter())
        count = self.env["tailor.garment.type"].search_count([])
        self.assertGreaterEqual(count, 8)
        self.env["tailor.today"].load_starter()
        self.assertEqual(self.env["tailor.garment.type"].search_count([]), count)


@tagged("post_install", "-at_install")
class TestCron(TransactionCase):

    def test_scheduled_action_repeats(self):
        cron = self.env.ref("scidecs_tailoring.cron_scidecs_usage")
        self.assertTrue(cron.active)
        if "numbercall" in cron._fields:
            self.assertEqual(cron.numbercall, -1)
