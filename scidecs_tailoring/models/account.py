# -*- coding: utf-8 -*-
from odoo import fields, models
from odoo.exceptions import UserError
from odoo.tools import formatLang

from . import compat

NOT_PAID = ("draft", "canceled", "cancel", "rejected")  # "cancel" is Odoo 17
SEES = "scidecs_tailoring.group_tailor_counter,account.group_account_invoice"


class AccountMove(models.Model):
    _inherit = "account.move"

    tailor_order_id = fields.Many2one("tailor.order", string="Tailoring Order", readonly=True, copy=False, index="btree_not_null", groups=SEES)


class AccountPayment(models.Model):
    _inherit = "account.payment"

    tailor_order_id = fields.Many2one("tailor.order", string="Tailoring Order", readonly=True, copy=False, index="btree_not_null", groups=SEES)

    if compat.ODOO_MAJOR < 18:  # called "ref" on the journal entry there
        memo = fields.Char(related="move_id.ref", string="Memo", readonly=False)

    def _tailor_party_line(self):
        """The receivable or payable line of a payment."""
        return self.sudo().move_id.line_ids.filtered(lambda l: l.account_id.account_type in ("asset_receivable", "liability_payable"))


class TailorBranch(models.Model):
    _inherit = "tailor.branch"

    def _money(self, amount):
        return formatLang(self.env, amount, currency_obj=self.currency_id)

    def _pay(self, partner, amount, journal, memo, inbound=True, supplier=False, **extra):
        """Record money received or given back as a posted Odoo payment.

        The counter has no accounting rights, so this runs with sudo after the checks of the calling method.
        """
        self.ensure_one()
        company, currency = self.company_id, self.currency_id
        if currency.compare_amounts(amount, 0) <= 0:
            raise UserError(self.env._("Enter an amount above zero."))
        journal = journal.sudo()
        if journal.company_id != company or journal.type not in ("cash", "bank", "credit"):
            raise UserError(self.env._("Choose a cash, bank or card journal of %s.", company.name))
        if journal.currency_id and journal.currency_id != currency:
            raise UserError(self.env._("%s uses another currency.", journal.name))
        direction = "inbound" if inbound else "outbound"
        payment = self.env["account.payment"].sudo().with_company(company).create(dict({
            "payment_type": direction, "partner_type": "supplier" if supplier else "customer", "partner_id": partner.id,
            "amount": amount, "currency_id": currency.id, "journal_id": journal.id, "date": self._today(), "memo": memo}, **extra))
        if compat.ODOO_MAJOR < 18:
            if payment.tailor_order_id:
                payment.move_id.tailor_order_id = payment.tailor_order_id
        elif not payment.outstanding_account_id:
            payment.outstanding_account_id = payment._get_outstanding_account(direction)
        payment.action_post()
        return payment

    def _general_journal(self):
        self.ensure_one()
        journal = self.sudo().pay_journal_id or self.env["account.journal"].sudo().search(
            [("type", "=", "general"), ("company_id", "=", self.company_id.id)], limit=1)
        if not journal:
            raise UserError(self.env._("Create a journal of type Miscellaneous for %s first.", self.company_id.name))
        return journal
