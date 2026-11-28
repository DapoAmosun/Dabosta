# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError, UserError


class FarmFeedLog(models.Model):
    _name = 'farm.feed.log'
    _description = 'Feed Consumption Log'
    _inherit = ['mail.thread']
    _order = 'date desc, id desc'

    date = fields.Date(default=fields.Date.context_today, required=True)
    farm_id = fields.Many2one(
        'farm.farm', required=True, default=lambda self: self.env['farm.farm'].search([], limit=1))
    company_id = fields.Many2one(related='farm_id.company_id', store=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    flock_id = fields.Many2one('farm.flock', domain="[('farm_id', '=', farm_id), ('state', '=', 'active')]")
    animal_id = fields.Many2one('farm.animal', domain="[('farm_id', '=', farm_id), ('state', '=', 'active')]")
    housing_id = fields.Many2one('farm.housing', string='Pen / House',
                                 domain="[('farm_id', '=', farm_id)]")
    product_id = fields.Many2one(
        'product.product', string='Feed', required=True,
        domain="[('farm_product_type', '=', 'feed')]")
    source_warehouse_id = fields.Many2one('stock.warehouse', string='Source Warehouse', copy=False)
    source_warehouse_root_id = fields.Many2one(related="source_warehouse_id.view_location_id")
    source_location_id = fields.Many2one('stock.location', string='Source Stock Location', copy=False)

    @api.onchange('farm_id', 'product_id')
    def _onchange_feed_source(self):
        for rec in self:
            rec.source_warehouse_id = False
            rec.source_location_id = False
            if not rec.farm_id:
                continue
            company = rec.farm_id.company_id
            product = rec.product_id.with_company(company)
            location = product.farm_feed_source_location_id or rec.farm_id.stock_location_id
            warehouses = self.env['stock.warehouse'].search([('company_id', '=', company.id)])
            if location:
                warehouse = warehouses.filtered(lambda w: self.env['stock.location'].search_count([
                    ('id', '=', location.id), ('id', 'child_of', w.view_location_id.id)]))[:1]
                rec.source_warehouse_id = warehouse
                rec.source_location_id = location
            elif len(warehouses) == 1:
                rec.source_warehouse_id = warehouses
                rec.source_location_id = warehouses.lot_stock_id

    @api.onchange('source_warehouse_id')
    def _onchange_feed_warehouse(self):
        for rec in self:
            if not rec.source_warehouse_id:
                rec.source_location_id = False
            elif not rec.source_location_id or not self.env['stock.location'].search_count([
                ('id', '=', rec.source_location_id.id),
                ('id', 'child_of', rec.source_warehouse_id.view_location_id.id)]):
                rec.source_location_id = rec.source_warehouse_id.lot_stock_id

    def write(self, vals):
        if {'source_warehouse_id', 'source_location_id', 'product_id', 'qty', 'farm_id', 'state', 'stock_move_id'} & vals.keys():
            if any(rec.state == 'done' and rec.stock_move_id for rec in self):
                raise UserError(_('Posted feed consumption cannot be changed.'))
        return super().write(vals)

    qty = fields.Float('Quantity', required=True)
    uom_id = fields.Many2one(related='product_id.uom_id')
    cost = fields.Monetary(readonly=True, copy=False)
    state = fields.Selection([('draft', 'Draft'), ('done', 'Done')], default='draft',
                             required=True, tracking=True)
    stock_move_id = fields.Many2one('stock.move', readonly=True, copy=False)
    note = fields.Char()

    @api.constrains('qty')
    def _check_qty(self):
        for rec in self:
            if rec.qty <= 0:
                raise ValidationError(_("Quantity must be positive."))

    @api.constrains('flock_id', 'animal_id', 'housing_id')
    def _check_target(self):
        for rec in self:
            if not (rec.flock_id or rec.animal_id or rec.housing_id):
                raise ValidationError(_("Select a flock, an animal or a pen / house."))

    @api.depends('product_id', 'date', 'flock_id', 'animal_id', 'housing_id')
    def _compute_display_name(self):
        for rec in self:
            target = rec.flock_id.name or rec.animal_id.display_name or rec.housing_id.name or ''
            rec.display_name = "%s - %s" % (rec.product_id.display_name or '', target)

    def action_confirm(self):
        for rec in self:
            if rec.state != 'draft':
                continue
            farm = rec.farm_id
            product = rec.product_id.with_company(farm.company_id)
            if product.is_storable:
                warehouse = rec.source_warehouse_id
                location = rec.source_location_id
                if not warehouse or not location:
                    raise UserError(_('Select the source warehouse and stock location before confirming.'))
                if warehouse.company_id != farm.company_id or location.company_id != farm.company_id or location.usage != 'internal' or not self.env['stock.location'].search_count([
                    ('id', '=', location.id), ('id', 'child_of', warehouse.view_location_id.id)]):
                    raise UserError(_('Select an internal location in the source warehouse belonging to the farm company.'))
                if product.tracking != 'none':
                    raise UserError(_('Lot or serial tracked feed requires a dedicated lot selection workflow.'))
                available = self.env['stock.quant'].with_company(farm.company_id)._get_available_quantity(product, location, strict=True)
                from odoo.tools.float_utils import float_compare
                if float_compare(available, rec.qty, precision_rounding=product.uom_id.rounding) < 0:
                    raise UserError(_('Insufficient available feed in %s: %s available.') % (location.display_name, available))
            else:
                location = rec.source_location_id
            rec.stock_move_id = farm._do_stock_move(
                product, rec.qty, location,
                product.property_stock_inventory, rec.display_name)
            rec.write({'state': 'done', 'cost': rec.qty * product.standard_price})

    def action_reset(self):
        from odoo.exceptions import UserError
        for rec in self:
            if rec.stock_move_id:
                raise UserError(_("This log already consumed stock and cannot be reset."))
        self.write({'state': 'draft'})
