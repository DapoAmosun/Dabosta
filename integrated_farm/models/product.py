# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    farm_product_type = fields.Selection(
        [('feed', 'Feed'), ('medication', 'Medication'), ('vaccine', 'Vaccine'),
         ('egg', 'Eggs / Farm Produce'), ('seed', 'Seed / Planting Material'),
         ('fertilizer', 'Fertilizer / Manure'), ('agrochemical', 'Pesticide / Herbicide'),
         ('crop', 'Harvested Crop'), ('other', 'Other Farm Input')],
        string='Farm Product Type', index=True)
    farm_feed_category = fields.Selection(
        [('starter', 'Starter'), ('grower', 'Grower'), ('finisher', 'Finisher'),
         ('layer', 'Layer Mash'), ('breeder', 'Breeder'), ('concentrate', 'Concentrate'),
         ('forage', 'Forage / Hay / Silage'), ('supplement', 'Supplement / Premix')],
        string='Feed Category')
    farm_withdrawal_days = fields.Integer(
        string='Withdrawal Period (days)',
        help="Medication/vaccine: days after administration during which animals, birds, eggs or "
             "milk must not be sold or slaughtered. Pesticide/herbicide: pre-harvest interval "
             "(days) before crops may be harvested.")
    farm_species_ids = fields.Many2many('farm.species', string='Suitable For')

    farm_feed_source_location_id = fields.Many2one('stock.location', company_dependent=True,
        string='Default Feed Source Location', domain="[('usage', '=', 'internal')]",
        help='Default internal location for feed consumption in the active company.')

    @api.constrains('farm_feed_source_location_id')
    def _check_feed_source_location(self):
        for product in self:
            location = product.farm_feed_source_location_id
            if location and (location.usage != 'internal' or location.company_id != self.env.company):
                raise ValidationError(_('Feed source must be an internal location of the active company.'))

    farm_harvest_warehouse_id = fields.Many2one('stock.warehouse', company_dependent=True, string='Default Harvest Warehouse')
    farm_harvest_location_id = fields.Many2one('stock.location', company_dependent=True, string='Default Harvest Location', domain="[('usage', '=', 'internal')]")

    @api.onchange('farm_harvest_warehouse_id')
    def _onchange_farm_harvest_warehouse(self):
        self.farm_harvest_location_id = self.farm_harvest_warehouse_id.lot_stock_id

    @api.constrains('farm_harvest_warehouse_id', 'farm_harvest_location_id')
    def _check_farm_harvest_destination(self):
        for product in self:
            warehouse = product.farm_harvest_warehouse_id
            location = product.farm_harvest_location_id
            if warehouse and warehouse.company_id != self.env.company:
                raise ValidationError(_('Harvest warehouse must belong to the active company.'))
            if location and (location.usage != 'internal' or location.company_id != self.env.company):
                raise ValidationError(_('Harvest location must be internal and belong to the active company.'))
            if warehouse and location and not self.env['stock.location'].search_count([('id', '=', location.id), ('id', 'child_of', warehouse.view_location_id.id)]):
                raise ValidationError(_('Harvest location must belong to the selected warehouse.'))
