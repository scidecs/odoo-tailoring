# -*- coding: utf-8 -*-
"""Small shims so one code base installs on Odoo 17, 18, 19 and 20."""
from odoo import fields, models, release

ODOO_MAJOR = int(str(release.version_info[0]).split("~")[-1].split(".")[0])

# Odoo 19+ ignores ``_sql_constraints``; ``models.Constraint`` does not exist on
# Odoo 18. Both forms yield the same PostgreSQL constraint name.
HAS_CONSTRAINT = hasattr(models, "Constraint")

# ``type='json'`` is a deprecated alias of ``jsonrpc`` since Odoo 19.
JSON_ROUTE = "jsonrpc" if ODOO_MAJOR >= 19 else "json"


def sql_constraints(namespace, *specs):
    """Declare ``(key, definition, message)`` constraints in a model body."""
    if HAS_CONSTRAINT:
        for key, definition, message in specs:
            namespace["_%s" % key] = models.Constraint(definition, message)
    else:
        namespace["_sql_constraints"] = [tuple(spec) for spec in specs]


def has_field(env, model, field):
    return field in env[model]._fields


# All groups of a user, implied ones included.
USER_GROUPS_FIELD = "all_group_ids" if ODOO_MAJOR >= 19 else "groups_id"

# The groups given to a user directly.
OWN_GROUPS_FIELD = "group_ids" if ODOO_MAJOR >= 19 else "groups_id"

# List views were called "tree" up to Odoo 17.
LIST_VIEW = "list" if ODOO_MAJOR >= 18 else "tree"

def check_access(records, operation):
    """Raise ``AccessError`` when the user may not do ``operation`` on ``records``."""
    if ODOO_MAJOR >= 18:
        records.check_access(operation)
    else:
        records.check_access_rights(operation)
        records.check_access_rule(operation)


def document_tax_mode(company):
    """Odoo 20 decides per document whether prices include tax; 18 and 19 decide per tax (``None``)."""
    if ODOO_MAJOR >= 20:
        return company.account_price_include
    return None


def compute_taxes(taxes, price, currency, quantity=1.0, product=None, partner=None, mode=None):
    kwargs = {"document_tax_mode": mode} if ODOO_MAJOR >= 20 and mode else {}
    return taxes.compute_all(price, currency=currency, quantity=quantity, product=product, partner=partner, **kwargs)


def tax_totals(base_lines, partner, currency, company, mode=None):
    """(untaxed, tax, total) of ``(record, product, taxes, price, quantity)`` lines, from Odoo's own invoice tax engine."""
    Tax = company.env["account.tax"].sudo().with_company(company)
    if ODOO_MAJOR < 18:
        lines = [Tax._convert_to_tax_base_line_dict(
            record, partner=partner, currency=currency, product=product, taxes=taxes, price_unit=price, quantity=quantity,
            discount=0.0, rate=1.0) for record, product, taxes, price, quantity in base_lines]
        totals = Tax._compute_taxes(lines)["totals"][currency]
        untaxed, tax = currency.round(totals["amount_untaxed"]), currency.round(totals["amount_tax"])
        return untaxed, tax, currency.round(untaxed + tax)
    extra = {"document_tax_mode": mode} if mode else {}
    lines = [Tax._prepare_base_line_for_taxes_computation(
        record, tax_ids=taxes, quantity=quantity, price_unit=price, currency_id=currency, partner_id=partner,
        product_id=product, discount=0.0, rate=1.0, **extra) for record, product, taxes, price, quantity in base_lines]
    Tax._add_tax_details_in_base_lines(lines, company)
    Tax._round_base_lines_tax_details(lines, company)
    totals = Tax._get_tax_totals_summary(lines, currency, company)
    return totals["base_amount_currency"], totals["tax_amount_currency"], totals["total_amount_currency"]


def aggregator(value):
    """How lists add a column up: ``aggregator`` was called ``group_operator`` on Odoo 17."""
    return {"aggregator" if ODOO_MAJOR >= 18 else "group_operator": value}


# The decimal precision of quantities was renamed in Odoo 19.
QTY_DIGITS = "Product Unit" if ODOO_MAJOR >= 19 else "Product Unit of Measure"


def storable_values(env):
    """Values of a stocked product; up to Odoo 17 it was a product type of its own."""
    if has_field(env, "product.template", "is_storable"):
        return {"type": "consu", "is_storable": True}
    return {"detailed_type": "product"}


def is_stocked(product):
    return product.is_storable if "is_storable" in product._fields else product.type == "product"


def move_uom_field(env):
    """``product_uom`` on stock.move was renamed ``uom_id`` in Odoo 20."""
    return "product_uom" if "product_uom" in env["stock.move"]._fields else "uom_id"


def today(records):
    """The day at the shop, whatever the time zone of the user or of a scheduled action."""
    branch = records.env["tailor.branch"].sudo().search([("company_id", "=", records.env.company.id)], limit=1)
    return branch._today() if branch else fields.Date.context_today(records)
