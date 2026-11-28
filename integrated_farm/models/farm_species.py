# -*- coding: utf-8 -*-
from odoo import fields, models


class FarmSpecies(models.Model):
    _name = 'farm.species'
    _description = 'Farm Species / Bird Type'
    _order = 'category, name'

    name = fields.Char(required=True, translate=True)
    code = fields.Char()
    category = fields.Selection(
        [('livestock', 'Livestock'), ('poultry', 'Poultry')],
        required=True, default='livestock')
    purpose = fields.Selection(
        [('meat', 'Meat'), ('eggs', 'Eggs'), ('dual', 'Dual Purpose'),
         ('milk', 'Milk'), ('fibre', 'Wool / Fibre'), ('other', 'Other')],
        string='Main Purpose')
    gestation_days = fields.Integer(help="Average gestation period (livestock).")
    incubation_days = fields.Integer(help="Average incubation period (poultry).")
    active = fields.Boolean(default=True)
    color = fields.Integer()
    note = fields.Text()

    _name_uniq = models.Constraint('unique(name)', 'This species already exists.')
