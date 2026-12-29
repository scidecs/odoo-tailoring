# -*- coding: utf-8 -*-
{
    "name": "Tailoring & Boutique",
    "summary": "Measurements, orders, workshop stages, trials, fabric, delivery bills and tailor pay",
    "description": """
Tailoring & Boutique
====================
Measurements for every family member, orders with designs and fabric, a workshop board with a tag for each garment, trials and
alterations, part deliveries with matching invoices, bulk uniform orders and pay per piece for tailors, boutiques and
made-to-measure workshops. Free, for Odoo 17, 18, 19 and 20, Community and Enterprise.
""",
    "version": "17.0.1.0.0",
    "category": "Services",
    "author": "Scidecs",
    "maintainer": "Scidecs",
    "website": "https://www.scidecs.com/contact?source=odoo-store-tailoring",
    "support": "hello@scidecs.com",
    "license": "LGPL-3",
    "depends": ["base", "web", "mail", "product", "account", "stock"],
    "data": [
        "security/tailor_groups.xml",
        "security/ir.model.access.csv",
        "security/ir_rule_data.xml",
        "data/tailor_data.xml",
        "report/tailor_reports.xml",
        "views/tailor_wizard_views.xml",
        "views/tailor_setup_views.xml",
        "views/tailor_client_views.xml",
        "views/tailor_order_views.xml",
        "views/tailor_garment_views.xml",
        "views/tailor_staff_views.xml",
        "views/menus.xml",
        "data/scidecs_usage_data.xml",
        "data/tailor_setup.xml",
    ],
    "demo": ["demo/tailor_demo.xml"],
    "assets": {
        "web.assets_backend": [
            "scidecs_tailoring/static/src/today/today.scss",
            "scidecs_tailoring/static/src/today/today.js",
            "scidecs_tailoring/static/src/today/today.xml",
        ],
    },
    "images": ["static/description/cover.png"],
    "application": True,
    "installable": True,
    "auto_install": False,
}
