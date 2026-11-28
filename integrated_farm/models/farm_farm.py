# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.tools.float_utils import float_compare


class FarmFarm(models.Model):
    _name = 'farm.farm'
    _description = 'Farm'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name'

    name = fields.Char(required=True, tracking=True)
    code = fields.Char(size=10)
    active = fields.Boolean(default=True)
    color = fields.Integer()
    company_id = fields.Many2one(
        'res.company', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    manager_id = fields.Many2one(
        'res.users', string='Farm Manager', default=lambda self: self.env.user,
        help="Receives vaccination / breeding reminders.")
    partner_id = fields.Many2one('res.partner', string='Contact / Address')
    area = fields.Float(string='Area (ha)')
    stock_location_id = fields.Many2one(
        'stock.location', string='Farm Store Location', domain="[('usage', '=', 'internal')]",
        help="Internal location where feed, medication and eggs are stored. "
             "Defaults to the main stock location of the company warehouse.")
    egg_product_id = fields.Many2one(
        'product.product', string='Egg Product',
        domain="[('is_storable', '=', True), ('type', '=', 'consu')]",
        help="Confirmed egg collections add the good eggs of this product to the farm store. "
             "Use the 'Units' unit of measure and tick 'Track Inventory'.")
    income_account_id = fields.Many2one(
        'account.account', string='Default Income Account',
        domain="[('account_type', 'in', ('income', 'income_other'))]",
        help="Used on customer invoice lines that have no product (e.g. live animals).")

    harvest_warehouse_id = fields.Many2one('stock.warehouse', string='Default Harvest Warehouse', domain="[('company_id', '=', company_id)]")

    @api.constrains('harvest_warehouse_id', 'stock_location_id', 'company_id')
    def _check_harvest_warehouse(self):
        for farm in self:
            if farm.harvest_warehouse_id and farm.harvest_warehouse_id.company_id != farm.company_id:
                raise UserError(_('Harvest warehouse must belong to the farm company.'))

    milk_product_id = fields.Many2one('product.product', string='Milk Product')
    chick_product_id = fields.Many2one('product.product', string='Chick Product')

    def _post_harvest(self, product, qty, reference, lot=False, destination=None):
        self.ensure_one()
        if not product:
            raise UserError(_('No harvest product is configured for farm %s. Select a product before confirming.') % self.display_name)
        if product.type != 'consu' or not product.is_storable:
            raise UserError(_('Product %s must be Goods with Track Inventory enabled.') % product.display_name)
        if qty <= 0:
            raise UserError(_('Harvest quantity must be positive.'))
        product = product.with_company(self.company_id)
        src = product.property_stock_production
        dest = destination or self._get_store_location()
        if not src or src.usage != 'production' or dest.usage != 'internal':
            raise UserError(_('Configure production and internal storage locations.'))
        if any(x.company_id and x.company_id != self.company_id for x in (product, src, dest)):
            raise UserError(_('Product and locations must belong to the farm company.'))
        if product.tracking == 'serial':
            raise UserError(_('Serial-tracked harvests require individual serial numbers; use lot tracking instead.'))
        move = self.env['stock.move'].with_company(self.company_id).create({
            'origin': reference, 'product_id': product.id,
            'product_uom_qty': qty, 'product_uom': product.uom_id.id,
            'location_id': src.id, 'location_dest_id': dest.id, 'company_id': self.company_id.id,
        })
        move = move._action_confirm(merge=False)
        # Confirmation may already create move lines for production locations.
        # Replace those draft lines instead of appending a second full quantity.
        move.move_line_ids.unlink()
        vals = {'move_id': move.id, 'product_id': product.id, 'product_uom_id': product.uom_id.id,
                'quantity': qty, 'location_id': src.id, 'location_dest_id': dest.id,
                'company_id': self.company_id.id}
        if product.tracking == 'lot':
            lot = self.env['stock.lot'].create({'name': reference, 'product_id': product.id, 'company_id': self.company_id.id})
            vals['lot_id'] = lot.id
        self.env['stock.move.line'].create(vals)
        if float_compare(move.quantity, qty, precision_rounding=product.uom_id.rounding):
            raise UserError(_('Stock move quantity does not match the harvest quantity.'))
        move.picked = True
        move._action_done()
        if float_compare(move.quantity, qty, precision_rounding=product.uom_id.rounding):
            raise UserError(_('Posted stock quantity does not match the harvest quantity.'))
        return move

    # ---- Dashboard KPIs ----
    animal_count = fields.Integer(compute='_compute_kpis')
    flock_count = fields.Integer(compute='_compute_kpis')
    bird_count = fields.Integer(compute='_compute_kpis')
    eggs_today = fields.Integer(compute='_compute_kpis')
    eggs_month = fields.Integer(compute='_compute_kpis')
    pregnant_count = fields.Integer(compute='_compute_kpis')
    incubating_count = fields.Integer(compute='_compute_kpis')
    pending_health_count = fields.Integer(compute='_compute_kpis')
    expense_month = fields.Monetary(compute='_compute_kpis')
    sales_month = fields.Monetary(compute='_compute_kpis')
    field_count = fields.Integer(compute='_compute_kpis')
    crop_cycle_count = fields.Integer(compute='_compute_kpis')
    planted_area = fields.Float('Area Planted (ha)', compute='_compute_kpis')
    harvest_month = fields.Float('Harvest MTD', compute='_compute_kpis')
    crop_tasks_pending = fields.Integer(compute='_compute_kpis')

    _code_uniq = models.Constraint(
        'unique(code, company_id)', 'The farm code must be unique per company.')

    # ------------------------------------------------------------------
    def _sum_of(self, model, field_name, domain):
        res = self.env[model]._read_group(domain, [], [f'{field_name}:sum'])
        return res[0][0] or 0

    def _compute_kpis(self):
        today = fields.Date.context_today(self)
        month_start = today.replace(day=1)
        soon = today + timedelta(days=7)
        for farm in self:
            fid = farm.id
            farm.animal_count = self.env['farm.animal'].search_count(
                [('farm_id', '=', fid), ('state', '=', 'active')])
            farm.flock_count = self.env['farm.flock'].search_count(
                [('farm_id', '=', fid), ('state', '=', 'active')])
            farm.bird_count = int(farm._sum_of(
                'farm.flock', 'current_qty', [('farm_id', '=', fid), ('state', '=', 'active')]))
            farm.eggs_today = int(farm._sum_of(
                'farm.egg.production', 'total_eggs', [('farm_id', '=', fid), ('date', '=', today)]))
            farm.eggs_month = int(farm._sum_of(
                'farm.egg.production', 'total_eggs', [('farm_id', '=', fid), ('date', '>=', month_start)]))
            farm.pregnant_count = self.env['farm.breeding'].search_count(
                [('farm_id', '=', fid), ('state', '=', 'pregnant')])
            farm.incubating_count = self.env['farm.hatchery.batch'].search_count(
                [('farm_id', '=', fid), ('state', '=', 'incubating')])
            farm.pending_health_count = self.env['farm.health.event'].search_count(
                [('farm_id', '=', fid), ('state', '=', 'planned'), ('date', '<=', soon)])
            farm.expense_month = farm._sum_of(
                'farm.expense', 'amount',
                [('farm_id', '=', fid), ('state', 'in', ('confirmed', 'billed')), ('date', '>=', month_start)])
            farm.sales_month = farm._sum_of(
                'farm.sale.line', 'subtotal',
                [('farm_id', '=', fid), ('sale_state', 'in', ('confirmed', 'invoiced')),
                 ('date', '>=', month_start)])
            farm.field_count = self.env['farm.field'].search_count([('farm_id', '=', fid)])
            farm.crop_cycle_count = self.env['farm.crop.cycle'].search_count(
                [('farm_id', '=', fid), ('state', '=', 'growing')])
            farm.planted_area = farm._sum_of(
                'farm.crop.cycle', 'area', [('farm_id', '=', fid), ('state', '=', 'growing')])
            farm.harvest_month = farm._sum_of(
                'farm.crop.harvest', 'qty_net',
                [('farm_id', '=', fid), ('state', '=', 'confirmed'), ('date', '>=', month_start)])
            farm.crop_tasks_pending = self.env['farm.crop.operation'].search_count(
                [('farm_id', '=', fid), ('state', '=', 'planned'), ('date', '<=', soon)])

    # ------------------------------------------------------------------
    # Stock helpers shared by feed, health, egg and sale logic
    # ------------------------------------------------------------------
    def _get_store_location(self):
        self.ensure_one()
        if self.stock_location_id:
            return self.stock_location_id
        warehouse = self.env['stock.warehouse'].search(
            [('company_id', '=', self.company_id.id)], limit=1)
        if not warehouse:
            raise UserError(_("No warehouse found for company %s.", self.company_id.name))
        return warehouse.lot_stock_id

    def _do_stock_move(self, product, qty, location_src, location_dest, reference):
        """Create and validate a stock move. Skips products not tracked in inventory."""
        self.ensure_one()
        if not product or qty <= 0 or not product.is_storable:
            return self.env['stock.move']
        move = self.env['stock.move'].create({
            'origin': reference,
            'product_id': product.id,
            'product_uom_qty': qty,
            'product_uom': product.uom_id.id,
            'location_id': location_src.id,
            'location_dest_id': location_dest.id,
            'company_id': self.company_id.id,
        })
        move._action_confirm()
        move._action_assign()
        if move.quantity < qty:
            move.quantity = qty
        move.picked = True
        move._action_done()
        return move

    # ------------------------------------------------------------------
    # Dashboard drill-downs
    # ------------------------------------------------------------------
    def _month_start(self):
        return fields.Date.to_string(fields.Date.context_today(self).replace(day=1))

    def _open_action(self, name, model, domain):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': name,
            'res_model': model,
            'view_mode': 'list,form',
            'domain': domain,
            'context': {'default_farm_id': self.id},
        }

    def action_open_animals(self):
        return self._open_action(_('Livestock'), 'farm.animal',
                                 [('farm_id', '=', self.id), ('state', '=', 'active')])

    def action_open_flocks(self):
        return self._open_action(_('Active Flocks'), 'farm.flock',
                                 [('farm_id', '=', self.id), ('state', '=', 'active')])

    def action_open_eggs(self):
        return self._open_action(_('Egg Production (this month)'), 'farm.egg.production',
                                 [('farm_id', '=', self.id), ('date', '>=', self._month_start())])

    def action_open_pregnant(self):
        return self._open_action(_('Pregnant Animals'), 'farm.breeding',
                                 [('farm_id', '=', self.id), ('state', '=', 'pregnant')])

    def action_open_incubating(self):
        return self._open_action(_('Incubating Batches'), 'farm.hatchery.batch',
                                 [('farm_id', '=', self.id), ('state', '=', 'incubating')])

    def action_open_health(self):
        soon = fields.Date.to_string(fields.Date.context_today(self) + timedelta(days=7))
        return self._open_action(_('Health Tasks Due (7 days)'), 'farm.health.event',
                                 [('farm_id', '=', self.id), ('state', '=', 'planned'), ('date', '<=', soon)])

    def action_open_expenses(self):
        return self._open_action(_('Expenses (this month)'), 'farm.expense',
                                 [('farm_id', '=', self.id), ('date', '>=', self._month_start())])

    def action_open_sales(self):
        return self._open_action(_('Sales (this month)'), 'farm.sale',
                                 [('farm_id', '=', self.id), ('date', '>=', self._month_start())])

    def action_open_fields(self):
        return self._open_action(_('Fields & Plots'), 'farm.field', [('farm_id', '=', self.id)])

    def action_open_cycles(self):
        return self._open_action(_('Growing Crops'), 'farm.crop.cycle',
                                 [('farm_id', '=', self.id), ('state', '=', 'growing')])

    def action_open_harvests(self):
        return self._open_action(_('Harvests (this month)'), 'farm.crop.harvest',
                                 [('farm_id', '=', self.id), ('date', '>=', self._month_start())])

    def action_open_crop_tasks(self):
        soon = fields.Date.to_string(fields.Date.context_today(self) + timedelta(days=7))
        return self._open_action(_('Field Tasks Due (7 days)'), 'farm.crop.operation',
                                 [('farm_id', '=', self.id), ('state', '=', 'planned'), ('date', '<=', soon)])
