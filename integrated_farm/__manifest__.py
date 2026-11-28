# -*- coding: utf-8 -*-
{
    'name': 'Integrated Farm Management',
    'version': '19.0.1.5.0',
    'summary': 'Livestock, poultry, hatchery, health, feed, finance and dashboards for integrated farms',
    'description': """
Integrated Farm Management
==========================
A complete farm ERP layer for Odoo:

* Livestock: cattle, sheep, goats, rabbits, pigs ... individual animal records, weights,
  growth (ADG), milk yield, breeding / pregnancy / calving & offspring registration
* Poultry: layers, broilers, noilers, turkeys, ducks, quail ... flock (batch) management,
  mortality & culls, egg production & grading, bird weights, FCR
* Hatchery: incubation batches, fertility / hatchability KPIs, one-click flock creation
* Health: vaccination protocols, auto-generated schedules, treatments, withdrawal periods,
  reminders via scheduled activities
* Inventory: feed, medication and vaccine products with real stock moves
* Crops: fields/plots, crop cycles, crop calendars, field operations, inputs, harvests, PHI control
* Finance: farm expenses -> vendor bills, farm sales -> customer invoices, flock P&L
* Dashboards: farm kanban dashboard + graph/pivot analysis
    """,
    'category': 'Agriculture',
    'author': 'Grand Data Solutions',
    'website': 'https://granddatasolutions.com',
    'license': 'LGPL-3',
    'depends': ['base', 'web', 'mail', 'product', 'stock', 'account', 'sale_stock'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/sequence_data.xml',
        'data/species_data.xml',
        'data/expense_category_data.xml',
        'data/vaccination_data.xml',
        'data/cron_data.xml',
        'data/crop_data.xml',
        'data/crop_cron_data.xml',
        'views/farm_views.xml',
        'views/master_views.xml',
        'views/livestock_views.xml',
        'views/poultry_views.xml',
        'views/health_views.xml',
        'views/finance_views.xml',
        'views/product_views.xml',
        'views/report_views.xml',
        'views/menus.xml',
        'views/crop_views.xml',
        'views/crop_menus.xml',
        'views/dashboard_views.xml',
        'views/harvest_stock_views.xml',
        'views/sales_integration_views.xml',
    ],
    'assets': {'web.assets_backend': [
        'integrated_farm/static/src/js/dashboard.js',
        'integrated_farm/static/src/xml/dashboard.xml',
        'integrated_farm/static/src/css/dashboard.css',
    ]},
    'application': True,
    'installable': True,
}
