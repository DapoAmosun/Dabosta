# -*- coding: utf-8 -*-
from odoo import fields, models


class FarmHousing(models.Model):
    _name = 'farm.housing'
    _description = 'Pen / House / Coop'
    _order = 'farm_id, name'

    name = fields.Char(required=True)
    farm_id = fields.Many2one(
        'farm.farm', required=True, default=lambda self: self.env['farm.farm'].search([], limit=1))
    housing_type = fields.Selection(
        [('pen', 'Pen'), ('barn', 'Barn / Shed'), ('paddock', 'Paddock / Pasture'),
         ('hutch', 'Rabbit Hutch'), ('coop', 'Poultry House / Coop'), ('brooder', 'Brooder'),
         ('cage', 'Battery Cage'), ('hatchery', 'Hatchery Room / Incubator'), ('other', 'Other')],
        default='pen', required=True)
    capacity = fields.Integer(help="Maximum number of animals / birds.")
    active = fields.Boolean(default=True)
    note = fields.Text()
    animal_count = fields.Integer(compute='_compute_occupancy')
    bird_count = fields.Integer(compute='_compute_occupancy')

    def _compute_occupancy(self):
        for house in self:
            house.animal_count = self.env['farm.animal'].search_count(
                [('housing_id', '=', house.id), ('state', '=', 'active')])
            flocks = self.env['farm.flock'].search(
                [('housing_id', '=', house.id), ('state', '=', 'active')])
            house.bird_count = sum(flocks.mapped('current_qty'))
