from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.tools.float_utils import float_compare, float_round

class HarvestGuard(models.AbstractModel):
    _name = 'farm.harvest.guard'
    _description = 'Harvest posting safeguards'

    harvest_company_id = fields.Many2one('res.company', compute='_compute_harvest_company')
    harvest_warehouse_root_id = fields.Many2one('stock.location', related='harvest_warehouse_id.view_location_id')

    @api.depends('farm_id', 'farm_id.company_id')
    def _compute_harvest_company(self):
        for rec in self:
            rec.harvest_company_id = rec.farm_id.company_id
    harvest_warehouse_id = fields.Many2one('stock.warehouse', string='Destination Warehouse', copy=False)
    harvest_location_id = fields.Many2one('stock.location', string='Destination Stock Location', copy=False)
    harvest_split = fields.Boolean(string='Split Harvest', copy=False)
    harvest_move_count = fields.Integer(compute='_compute_harvest_move_count')

    def _harvest_product(self):
        self.ensure_one()
        fallback = {'farm.egg.production': 'egg_product_id', 'farm.milk.record': 'milk_product_id', 'farm.hatchery.batch': 'chick_product_id'}.get(self._name)
        return self.product_id or (self.farm_id[fallback] if fallback else self.env['product.product'])

    def _destination_defaults(self, product):
        self.ensure_one()
        farm = self.farm_id
        if not farm:
            return self.env['stock.warehouse'], self.env['stock.location']
        template = product.product_tmpl_id.with_company(farm.company_id) if product else self.env['product.template'].with_company(farm.company_id)
        product_warehouse = template.farm_harvest_warehouse_id if template else self.env['stock.warehouse']
        product_location = template.farm_harvest_location_id if template else self.env['stock.location']
        warehouse = product_warehouse or farm.harvest_warehouse_id
        location = product_location
        if not location:
            if product_warehouse:
                location = warehouse.lot_stock_id
            else:
                location = farm.stock_location_id or warehouse.lot_stock_id
                if warehouse and location and self._warehouse_for_location(location) != warehouse:
                    location = warehouse.lot_stock_id
        if not location:
            warehouses = self.env['stock.warehouse'].search([('company_id', '=', farm.company_id.id)], limit=2)
            if len(warehouses) == 1:
                warehouse = warehouses
                location = warehouse.lot_stock_id
        if location and not product_warehouse and product_location:
            warehouse = self._warehouse_for_location(location)
        elif location and not warehouse:
            warehouse = self._warehouse_for_location(location)
        return warehouse, location

    def _warehouse_for_location(self, location):
        return self.env['stock.warehouse'].search([('company_id', '=', self.farm_id.company_id.id), ('view_location_id', 'parent_of', location.id)], limit=1)

    @api.onchange('farm_id', 'product_id')
    def _onchange_harvest_destination(self):
        for rec in self:
            rec.harvest_warehouse_id, rec.harvest_location_id = rec._destination_defaults(rec._harvest_product())

    @api.onchange('harvest_warehouse_id')
    def _onchange_harvest_warehouse(self):
        for rec in self:
            if rec.harvest_warehouse_id and (not rec.harvest_location_id or rec._warehouse_for_location(rec.harvest_location_id) != rec.harvest_warehouse_id):
                rec.harvest_location_id = rec.harvest_warehouse_id.lot_stock_id

    def _validate_destination(self, warehouse, location):
        company = self.farm_id.company_id
        if not location or not location.active or location.usage != 'internal' or location.company_id != company:
            raise UserError(_('Select an active internal destination belonging to the farm company.'))
        if warehouse and (warehouse.company_id != company or not self.env['stock.location'].search_count([('id', '=', location.id), ('id', 'child_of', warehouse.view_location_id.id)])):
            raise UserError(_('Destination location must belong to the selected warehouse and farm company.'))

    def _post_allocated_harvest(self, product, qty, reference):
        self.ensure_one()
        if not product:
            raise UserError(_('Select a harvest product before confirming.'))
        rounding = product.uom_id.rounding
        if self.harvest_split:
            lines = self.harvest_allocation_ids
            if not lines or any(l.quantity <= 0 or float_compare(l.quantity, float_round(l.quantity, precision_rounding=rounding), precision_digits=9) for l in lines):
                raise UserError(_('Enter positive allocation quantities matching the product unit precision.'))
            if float_compare(sum(lines.mapped('quantity')), qty, precision_digits=9):
                raise UserError(_('Allocated quantities must equal the net harvest quantity.'))
            for line in lines:
                self._validate_destination(line.warehouse_id, line.location_id)
            moves = self.env['stock.move']
            for index, line in enumerate(lines, 1):
                move = self.farm_id._post_harvest(product, line.quantity, '%s / %s' % (reference, index), destination=line.location_id)
                line._set_posted_move(move)
                moves |= move
            return moves[0]
        if self.harvest_allocation_ids:
            raise UserError(_('Enable Split Harvest or remove the allocation lines.'))
        warehouse, location = self._destination_defaults(product)
        if self.harvest_location_id:
            location = self.harvest_location_id
            warehouse = self.harvest_warehouse_id or self._warehouse_for_location(location)
        elif self.harvest_warehouse_id:
            warehouse = self.harvest_warehouse_id
            location = warehouse.lot_stock_id
        self._validate_destination(warehouse, location)
        self.write({'harvest_warehouse_id': warehouse.id, 'harvest_location_id': location.id})
        return self.farm_id._post_harvest(product, qty, reference, destination=location)

    def _harvest_moves(self):
        self.ensure_one()
        return self.stock_move_id | self.harvest_allocation_ids.mapped('stock_move_id')

    def _compute_harvest_move_count(self):
        for rec in self:
            rec.harvest_move_count = len(rec._harvest_moves())

    def _lock_harvest(self):
        self.env.cr.execute('SELECT id FROM "%s" WHERE id = ANY(%%s) ORDER BY id FOR UPDATE' % self._table, [self.ids])
        self.invalidate_recordset()

    def write(self, vals):
        if any(r.stock_move_id for r in self) and set(vals) - {'note', 'flock_id'}:
            raise UserError(_('Posted harvests cannot be edited. Correct inventory through a documented stock adjustment.'))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _prevent_posted_delete(self):
        if any(r.stock_move_id for r in self):
            raise UserError(_('Posted harvests cannot be deleted.'))

    def action_open_harvest_move(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Harvest Stock Movements'), 'res_model': 'stock.move', 'view_mode': 'list,form', 'domain': [('id', 'in', self._harvest_moves().ids)]}

class Crop(models.Model):
    _name = 'farm.crop.harvest'
    _inherit = ['farm.crop.harvest', 'farm.harvest.guard']
    harvest_allocation_ids = fields.One2many('farm.harvest.allocation', 'crop_id', string='Stock Allocations', copy=False)

    @api.onchange('cycle_id')
    def _onchange_harvest_parent(self):
        self._onchange_harvest_destination()

    def action_confirm(self):
        self._lock_harvest()
        return super().action_confirm()

class Egg(models.Model):
    _name = 'farm.egg.production'
    _inherit = ['farm.egg.production', 'farm.harvest.guard']
    harvest_allocation_ids = fields.One2many('farm.harvest.allocation', 'egg_id', string='Stock Allocations', copy=False)

    def write(self, vals):
        if any(r.stock_move_id for r in self) and set(vals) - {'note'}:
            raise UserError(_('Posted egg collections cannot be edited.'))
        return super().write(vals)

    @api.onchange('flock_id')
    def _onchange_harvest_parent(self):
        self._onchange_harvest_destination()

    def action_confirm(self):
        self._lock_harvest()
        return super().action_confirm()

class Milk(models.Model):
    _name = 'farm.milk.record'
    _inherit = ['farm.milk.record', 'farm.harvest.guard']
    animal_id = fields.Many2one('farm.animal', ondelete='restrict')
    stock_move_id = fields.Many2one('stock.move', readonly=True, copy=False)
    product_id = fields.Many2one('product.product', string='Milk Product')
    harvest_allocation_ids = fields.One2many('farm.harvest.allocation', 'milk_id', string='Stock Allocations', copy=False)

    @api.onchange('animal_id')
    def _onchange_harvest_parent(self):
        self._onchange_harvest_destination()

    def action_confirm(self):
        self._lock_harvest()
        for rec in self.filtered(lambda r: not r.stock_move_id):
            product = rec.product_id or rec.farm_id.milk_product_id
            if not product or product.uom_id != self.env.ref('uom.product_uom_litre'):
                raise UserError(_('Configure a milk product using Litres.'))
            rec.product_id = product
            rec.stock_move_id = rec._post_allocated_harvest(product, rec.liters, 'Milk collection %s' % rec.id)

class Hatch(models.Model):
    _name = 'farm.hatchery.batch'
    _inherit = ['farm.hatchery.batch', 'farm.harvest.guard']
    stock_move_id = fields.Many2one('stock.move', readonly=True, copy=False)
    product_id = fields.Many2one('product.product', string='Chick Product')
    harvest_allocation_ids = fields.One2many('farm.harvest.allocation', 'hatch_id', string='Stock Allocations', copy=False)

    def action_hatch(self):
        self._lock_harvest()
        for rec in self.filtered(lambda r: r.state == 'incubating'):
            if min(rec.chicks_hatched, rec.culled_chicks, rec.infertile_eggs) < 0:
                raise UserError(_('Hatch quantities cannot be negative.'))
            product = rec.product_id or rec.farm_id.chick_product_id
            if rec.chicks_viable > 0:
                if not product or product.uom_id != self.env.ref('uom.product_uom_unit'):
                    raise UserError(_('Configure a chick product using Units.'))
                rec.product_id = product
                move = rec._post_allocated_harvest(product, rec.chicks_viable, 'Hatchery output %s' % rec.id)
                super(Hatch, rec).action_hatch()
                rec.stock_move_id = move
            else:
                super(Hatch, rec).action_hatch()

class OtherHarvest(models.Model):
    _name = 'farm.other.harvest'
    _inherit = ['farm.harvest.guard']
    _description = 'Other Farm Harvest'
    name = fields.Char(required=True)
    farm_id = fields.Many2one('farm.farm', required=True)
    company_id = fields.Many2one(related='farm_id.company_id', store=True)
    date = fields.Date(default=fields.Date.context_today, required=True)
    category = fields.Selection([('poultry','Poultry'),('livestock','Livestock'),('other','Other')], required=True)
    product_id = fields.Many2one('product.product', required=True)
    uom_id = fields.Many2one(related='product_id.uom_id')
    qty = fields.Float(required=True)
    rejected = fields.Float()
    stock_move_id = fields.Many2one('stock.move', readonly=True, copy=False)
    note = fields.Char()
    harvest_allocation_ids = fields.One2many('farm.harvest.allocation', 'other_id', string='Stock Allocations', copy=False)

    def action_confirm(self):
        self._lock_harvest()
        for rec in self.filtered(lambda r: not r.stock_move_id):
            if rec.rejected < 0 or rec.qty <= rec.rejected:
                raise UserError(_('Enter a positive net harvest quantity.'))
            rec.stock_move_id = rec._post_allocated_harvest(rec.product_id, rec.qty-rec.rejected, 'Other harvest %s' % rec.id)


class HarvestAllocation(models.Model):
    _name = 'farm.harvest.allocation'
    _description = 'Harvest Stock Allocation'

    crop_id = fields.Many2one('farm.crop.harvest', ondelete='cascade')
    egg_id = fields.Many2one('farm.egg.production', ondelete='cascade')
    milk_id = fields.Many2one('farm.milk.record', ondelete='cascade')
    hatch_id = fields.Many2one('farm.hatchery.batch', ondelete='cascade')
    other_id = fields.Many2one('farm.other.harvest', ondelete='cascade')
    company_id = fields.Many2one('res.company', compute='_compute_company', store=True)
    warehouse_id = fields.Many2one('stock.warehouse', required=True)
    warehouse_root_id = fields.Many2one('stock.location', related='warehouse_id.view_location_id')
    location_id = fields.Many2one('stock.location', required=True)
    quantity = fields.Float(required=True)
    stock_move_id = fields.Many2one('stock.move', readonly=True, copy=False)

    def _parents(self):
        self.ensure_one()
        return [self[k] for k in ('crop_id','egg_id','milk_id','hatch_id','other_id') if self[k]]

    @api.depends('crop_id.farm_id.company_id','egg_id.farm_id.company_id','milk_id.farm_id.company_id','hatch_id.farm_id.company_id','other_id.farm_id.company_id')
    def _compute_company(self):
        for line in self:
            parents = line._parents()
            line.company_id = parents[0].farm_id.company_id if parents else False

    @api.constrains('crop_id','egg_id','milk_id','hatch_id','other_id','warehouse_id','location_id','quantity')
    def _check_allocation(self):
        for line in self:
            parents = line._parents()
            if len(parents) != 1 or line.quantity <= 0:
                raise UserError(_('An allocation requires one harvest and a positive quantity.'))
            parent = parents[0]
            parent._validate_destination(line.warehouse_id, line.location_id)
            if parent.stock_move_id:
                raise UserError(_('Posted harvest allocations cannot be changed.'))

    @api.onchange('warehouse_id')
    def _onchange_warehouse(self):
        self.location_id = self.warehouse_id.lot_stock_id

    def _set_posted_move(self, move):
        return super(HarvestAllocation, self).write({'stock_move_id': move.id})

    @api.model_create_multi
    def create(self, vals_list):
        if any(v.get('stock_move_id') for v in vals_list):
            raise UserError(_('Stock movement links are generated by harvest confirmation.'))
        return super().create(vals_list)

    def write(self, vals):
        if 'stock_move_id' in vals:
            raise UserError(_('Stock movement links are generated by harvest confirmation.'))
        if any(line.stock_move_id or any(p.stock_move_id for p in line._parents()) for line in self):
            raise UserError(_('Posted harvest allocations cannot be changed.'))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _check_delete(self):
        if any(line.stock_move_id or any(p.stock_move_id for p in line._parents()) for line in self):
            raise UserError(_('Posted harvest allocations cannot be deleted.'))
