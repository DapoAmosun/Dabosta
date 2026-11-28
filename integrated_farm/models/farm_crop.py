# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError

OPERATION_TYPES = [
    ('land_prep', 'Land Preparation'), ('planting', 'Planting / Sowing'),
    ('fertilizing', 'Fertilizing / Manuring'), ('irrigation', 'Irrigation'),
    ('weeding', 'Weeding'), ('pest_control', 'Pest / Disease Control'),
    ('scouting', 'Scouting / Inspection'), ('pruning', 'Pruning / Staking'),
    ('other', 'Other'),
]
INPUT_DOMAIN = "[('farm_product_type', 'in', ('seed', 'fertilizer', 'agrochemical', 'other'))]"


class FarmCrop(models.Model):
    _name = 'farm.crop'
    _description = 'Crop'
    _order = 'category, name'

    name = fields.Char(required=True, translate=True)
    code = fields.Char()
    category = fields.Selection(
        [('cereal', 'Cereals & Grains'), ('legume', 'Legumes & Pulses'),
         ('vegetable', 'Vegetables'), ('fruit', 'Fruits'), ('root', 'Roots & Tubers'),
         ('fodder', 'Fodder / Forage'), ('industrial', 'Oil & Industrial Crops'),
         ('other', 'Other')], required=True, default='cereal')
    growth_days = fields.Integer('Days to Maturity', help="Planting to (first) harvest.")
    default_yield_per_ha = fields.Float('Typical Yield (per ha)',
                                        help="Indicative yield in the harvest product's unit (e.g. kg/ha).")
    seed_rate_per_ha = fields.Float('Seed Rate (per ha)')
    spacing = fields.Char('Spacing', help="e.g. 75 cm x 25 cm")
    product_id = fields.Many2one(
        'product.product', string='Harvest Product',
        domain="[('farm_product_type', 'in', ('crop', 'feed', 'other'))]",
        help="Product added to stock when a harvest is confirmed. For fodder crops used as animal "
             "feed, pick a product of type 'Feed' so it can be used in feed logs.")
    calendar_ids = fields.One2many('farm.crop.calendar', 'crop_id', string='Crop Calendar')
    active = fields.Boolean(default=True)
    color = fields.Integer()
    note = fields.Text()

    _name_uniq = models.Constraint('unique(name)', 'This crop already exists.')


class FarmCropCalendar(models.Model):
    _name = 'farm.crop.calendar'
    _description = 'Crop Calendar Step'
    _order = 'crop_id, days_after_planting, id'

    crop_id = fields.Many2one('farm.crop', required=True, ondelete='cascade')
    name = fields.Char('Step', required=True)
    operation_type = fields.Selection(OPERATION_TYPES, required=True, default='other')
    days_after_planting = fields.Integer(
        help="Negative values schedule the step before planting (e.g. land preparation).")
    product_id = fields.Many2one('product.product', string='Input', domain=INPUT_DOMAIN)
    qty_per_ha = fields.Float('Input Quantity per ha')
    note = fields.Char()


class FarmField(models.Model):
    _name = 'farm.field'
    _description = 'Field / Plot'
    _inherit = ['mail.thread']
    _order = 'farm_id, name'

    name = fields.Char('Field / Plot', required=True, tracking=True)
    code = fields.Char()
    active = fields.Boolean(default=True)
    farm_id = fields.Many2one(
        'farm.farm', required=True, tracking=True,
        default=lambda self: self.env['farm.farm'].search([], limit=1))
    company_id = fields.Many2one(related='farm_id.company_id', store=True)
    area = fields.Float('Area (ha)', required=True, tracking=True)
    soil_type = fields.Selection(
        [('sandy', 'Sandy'), ('sandy_loam', 'Sandy Loam'), ('loam', 'Loam'),
         ('clay_loam', 'Clay Loam'), ('clay', 'Clay'), ('silt', 'Silt'), ('other', 'Other')])
    soil_ph = fields.Float('Soil pH', digits=(4, 1))
    irrigation = fields.Selection(
        [('rainfed', 'Rain-fed'), ('drip', 'Drip'), ('sprinkler', 'Sprinkler'),
         ('flood', 'Flood / Furrow'), ('manual', 'Manual / Watering Can')], default='rainfed')
    latitude = fields.Float(digits=(10, 6))
    longitude = fields.Float(digits=(10, 6))
    note = fields.Text()
    cycle_ids = fields.One2many('farm.crop.cycle', 'field_id', string='Crop Cycles')
    cycle_count = fields.Integer(compute='_compute_cycle_count')
    current_cycle_id = fields.Many2one('farm.crop.cycle', compute='_compute_current_cycle', store=True)
    free_area = fields.Float('Free Area (ha)', compute='_compute_free_area')

    @api.constrains('area')
    def _check_area(self):
        for rec in self:
            if rec.area <= 0:
                raise ValidationError(_("The field area must be positive."))

    @api.depends('cycle_ids')
    def _compute_cycle_count(self):
        for rec in self:
            rec.cycle_count = len(rec.cycle_ids)

    @api.depends('cycle_ids.state')
    def _compute_current_cycle(self):
        for rec in self:
            growing = rec.cycle_ids.filtered(lambda c: c.state == 'growing')
            rec.current_cycle_id = growing[:1]

    @api.depends('area', 'cycle_ids.state', 'cycle_ids.area')
    def _compute_free_area(self):
        for rec in self:
            used = sum(rec.cycle_ids.filtered(lambda c: c.state == 'growing').mapped('area'))
            rec.free_area = max(rec.area - used, 0.0)

    def action_view_cycles(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Crop Cycles'),
            'res_model': 'farm.crop.cycle', 'view_mode': 'list,form',
            'domain': [('field_id', '=', self.id)],
            'context': {'default_field_id': self.id, 'default_farm_id': self.farm_id.id},
        }


class FarmCropCycle(models.Model):
    _name = 'farm.crop.cycle'
    _description = 'Crop Cycle / Planting'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'planting_date desc, id desc'

    name = fields.Char('Reference', default=lambda self: _('New'), copy=False, readonly=True)
    active = fields.Boolean(default=True)
    farm_id = fields.Many2one(
        'farm.farm', required=True, tracking=True,
        default=lambda self: self.env['farm.farm'].search([], limit=1))
    company_id = fields.Many2one(related='farm_id.company_id', store=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    field_id = fields.Many2one('farm.field', string='Field / Plot', required=True, tracking=True,
                               domain="[('farm_id', '=', farm_id)]")
    crop_id = fields.Many2one('farm.crop', string='Crop', required=True, tracking=True)
    variety = fields.Char('Variety / Cultivar')
    season = fields.Selection(
        [('rainy', 'Rainy / Wet Season'), ('dry', 'Dry Season'), ('all', 'All Year / Irrigated')],
        default='rainy')
    planting_date = fields.Date(default=fields.Date.context_today, required=True, tracking=True)
    growth_days = fields.Integer(related='crop_id.growth_days')
    expected_harvest_date = fields.Date(compute='_compute_expected_harvest', store=True)
    harvest_end_date = fields.Date(copy=False)
    area = fields.Float('Area Planted (ha)', compute='_compute_area', store=True, readonly=False,
                        required=True)
    expected_yield = fields.Float(compute='_compute_expected_yield')
    state = fields.Selection(
        [('draft', 'Planned'), ('growing', 'Growing'), ('harvested', 'Harvested'),
         ('cancelled', 'Cancelled')], default='draft', required=True, tracking=True)
    note = fields.Text()

    operation_ids = fields.One2many('farm.crop.operation', 'cycle_id', string='Field Operations')
    harvest_ids = fields.One2many('farm.crop.harvest', 'cycle_id', string='Harvests')
    expense_ids = fields.One2many('farm.expense', 'cycle_id', string='Expenses')
    sale_line_ids = fields.One2many('farm.sale.line', 'cycle_id', string='Sales')

    growth_progress = fields.Float('Growth Progress', compute='_compute_progress')
    days_to_harvest = fields.Integer(compute='_compute_progress')
    total_harvested = fields.Float('Net Harvest', compute='_compute_harvest')
    total_rejected = fields.Float('Rejects / Losses', compute='_compute_harvest')
    yield_per_ha = fields.Float('Yield per ha', compute='_compute_harvest')
    in_phi = fields.Boolean('Within Pre-Harvest Interval', compute='_compute_phi')
    phi_end_date = fields.Date('Safe to Harvest From', compute='_compute_phi')

    input_cost = fields.Monetary('Inputs & Labour', compute='_compute_financials')
    other_cost = fields.Monetary('Other Expenses', compute='_compute_financials')
    total_cost = fields.Monetary(compute='_compute_financials')
    revenue = fields.Monetary(compute='_compute_financials')
    profit = fields.Monetary(compute='_compute_financials')
    cost_per_unit = fields.Float('Cost per Unit Harvested', compute='_compute_financials')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('farm.crop.cycle') or _('New')
        return super().create(vals_list)

    @api.depends('planting_date', 'crop_id.growth_days')
    def _compute_expected_harvest(self):
        for c in self:
            days = c.crop_id.growth_days
            c.expected_harvest_date = c.planting_date + timedelta(days=days) \
                if c.planting_date and days else False

    @api.depends('field_id')
    def _compute_area(self):
        for c in self:
            c.area = c.field_id.area

    @api.depends('area', 'crop_id.default_yield_per_ha')
    def _compute_expected_yield(self):
        for c in self:
            c.expected_yield = c.area * c.crop_id.default_yield_per_ha

    def _compute_progress(self):
        today = fields.Date.context_today(self)
        for c in self:
            progress, left = 0.0, 0
            if c.state == 'harvested':
                progress = 100.0
            elif c.state == 'growing' and c.growth_days and c.planting_date:
                elapsed = (today - c.planting_date).days
                progress = max(0.0, min(100.0, elapsed / c.growth_days * 100.0))
                if c.expected_harvest_date:
                    left = (c.expected_harvest_date - today).days
            c.growth_progress = progress
            c.days_to_harvest = left

    @api.depends('harvest_ids.qty_net', 'harvest_ids.qty_rejected', 'harvest_ids.state', 'area')
    def _compute_harvest(self):
        for c in self:
            done = c.harvest_ids.filtered(lambda h: h.state == 'confirmed')
            c.total_harvested = sum(done.mapped('qty_net'))
            c.total_rejected = sum(done.mapped('qty_rejected'))
            c.yield_per_ha = c.total_harvested / c.area if c.area else 0.0

    @api.depends('operation_ids.state', 'operation_ids.withdrawal_end_date')
    def _compute_phi(self):
        today = fields.Date.context_today(self)
        for c in self:
            dates = [o.withdrawal_end_date for o in c.operation_ids
                     if o.state == 'done' and o.withdrawal_end_date]
            c.phi_end_date = max(dates) if dates else False
            c.in_phi = bool(c.phi_end_date and c.phi_end_date >= today)

    @api.depends('operation_ids.cost', 'operation_ids.state', 'expense_ids.amount',
                 'expense_ids.state', 'sale_line_ids.subtotal', 'sale_line_ids.sale_state',
                 'harvest_ids.qty_net', 'harvest_ids.state')
    def _compute_financials(self):
        for c in self:
            c.input_cost = sum(c.operation_ids.filtered(lambda o: o.state == 'done').mapped('cost'))
            c.other_cost = sum(c.expense_ids.filtered(
                lambda e: e.state in ('confirmed', 'billed')).mapped('amount'))
            c.total_cost = c.input_cost + c.other_cost
            c.revenue = sum(c.sale_line_ids.filtered(
                lambda l: l.sale_state in ('confirmed', 'invoiced')).mapped('subtotal'))
            c.profit = c.revenue - c.total_cost
            net = sum(c.harvest_ids.filtered(lambda h: h.state == 'confirmed').mapped('qty_net'))
            c.cost_per_unit = c.total_cost / net if net else 0.0

    @api.constrains('area', 'field_id')
    def _check_area(self):
        for c in self:
            if c.area <= 0:
                raise ValidationError(_("The planted area must be positive."))
            if c.area > c.field_id.area + 1e-6:
                raise ValidationError(_(
                    "The planted area (%(area).2f ha) exceeds the field area (%(field).2f ha).",
                    area=c.area, field=c.field_id.area))

    # ---- Actions ----
    def action_start(self):
        for c in self:
            others = self.search([('field_id', '=', c.field_id.id), ('state', '=', 'growing'),
                                  ('id', '!=', c.id)])
            free = c.field_id.area - sum(others.mapped('area'))
            if c.area > free + 1e-6:
                raise UserError(_(
                    "Field %(field)s only has %(free).2f ha free (other crops are growing there).",
                    field=c.field_id.name, free=max(free, 0.0)))
            c.state = 'growing'

    def action_mark_harvested(self):
        for c in self:
            if c.harvest_ids.filtered(lambda h: h.state == 'draft'):
                raise UserError(_("Confirm or delete the draft harvest records of %s first.", c.name))
            c.write({'state': 'harvested', 'harvest_end_date': fields.Date.context_today(self)})

    def action_cancel(self):
        self.write({'state': 'cancelled'})

    def action_reset_draft(self):
        self.write({'state': 'draft', 'harvest_end_date': False})

    def action_generate_calendar(self):
        Operation = self.env['farm.crop.operation']
        created = 0
        for c in self:
            vals_list = []
            for step in c.crop_id.calendar_ids:
                if Operation.search_count([('cycle_id', '=', c.id), ('calendar_id', '=', step.id)]):
                    continue
                vals_list.append({
                    'cycle_id': c.id,
                    'calendar_id': step.id,
                    'operation_type': step.operation_type,
                    'date': c.planting_date + timedelta(days=step.days_after_planting),
                    'product_id': step.product_id.id,
                    'qty': step.qty_per_ha * c.area if step.product_id else 0.0,
                    'note': step.name,
                    'state': 'planned',
                })
            created += len(Operation.create(vals_list))
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'title': _('Crop calendar'),
                       'message': _('%s planned operation(s) created.', created),
                       'type': 'success', 'sticky': False},
        }

    @api.model
    def _cron_harvest_reminders(self):
        limit = fields.Date.context_today(self) + timedelta(days=7)
        summary = _('Harvest expected')
        for c in self.search([('state', '=', 'growing'), ('expected_harvest_date', '!=', False),
                              ('expected_harvest_date', '<=', limit)]):
            if c.activity_ids.filtered(lambda a: a.summary == summary):
                continue
            user = c.farm_id.manager_id or self.env.ref('base.user_admin')
            c.activity_schedule(
                'mail.mail_activity_data_todo', date_deadline=c.expected_harvest_date,
                summary=summary,
                note=_('%(crop)s on %(field)s is due for harvest around %(date)s.',
                       crop=c.crop_id.name, field=c.field_id.name, date=c.expected_harvest_date),
                user_id=user.id)


class FarmCropOperation(models.Model):
    _name = 'farm.crop.operation'
    _description = 'Crop Operation (Field Activity)'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    cycle_id = fields.Many2one('farm.crop.cycle', required=True, ondelete='cascade')
    field_id = fields.Many2one(related='cycle_id.field_id', store=True)
    crop_id = fields.Many2one(related='cycle_id.crop_id', store=True)
    farm_id = fields.Many2one(related='cycle_id.farm_id', store=True)
    company_id = fields.Many2one(related='farm_id.company_id', store=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    calendar_id = fields.Many2one('farm.crop.calendar', ondelete='set null', copy=False)
    operation_type = fields.Selection(OPERATION_TYPES, required=True, default='other', tracking=True)
    date = fields.Date(default=fields.Date.context_today, required=True, tracking=True)
    state = fields.Selection(
        [('planned', 'Planned'), ('done', 'Done'), ('cancelled', 'Cancelled')],
        default='planned', required=True, tracking=True)
    user_id = fields.Many2one('res.users', string='Responsible')
    product_id = fields.Many2one('product.product', string='Input Used', domain=INPUT_DOMAIN)
    qty = fields.Float('Quantity Used')
    uom_id = fields.Many2one(related='product_id.uom_id')
    labour_hours = fields.Float()
    labour_cost = fields.Monetary(help="Internal costing only (no accounting entry). "
                                       "Record paid wages through Farm Expenses.")
    cost = fields.Monetary('Total Cost', readonly=True, copy=False)
    withdrawal_end_date = fields.Date('Pre-Harvest Interval Ends', compute='_compute_withdrawal',
                                      store=True)
    stock_move_id = fields.Many2one('stock.move', readonly=True, copy=False)
    reminder_sent = fields.Boolean(copy=False)
    is_overdue = fields.Boolean(compute='_compute_overdue')
    note = fields.Text()

    @api.depends('cycle_id.name', 'operation_type')
    def _compute_display_name(self):
        types = dict(OPERATION_TYPES)
        for op in self:
            op.display_name = "%s - %s" % (types.get(op.operation_type, ''), op.cycle_id.name or '')

    @api.depends('state', 'date', 'product_id.farm_withdrawal_days')
    def _compute_withdrawal(self):
        for op in self:
            days = op.product_id.farm_withdrawal_days
            op.withdrawal_end_date = op.date + timedelta(days=days) \
                if op.state == 'done' and days and op.date else False

    def _compute_overdue(self):
        today = fields.Date.context_today(self)
        for op in self:
            op.is_overdue = op.state == 'planned' and op.date and op.date < today

    @api.constrains('qty', 'labour_hours', 'labour_cost')
    def _check_positive(self):
        for op in self:
            if op.qty < 0 or op.labour_hours < 0 or op.labour_cost < 0:
                raise ValidationError(_("Quantities, hours and costs cannot be negative."))

    def action_done(self):
        for op in self:
            if op.state != 'planned':
                continue
            if op.cycle_id.state in ('cancelled', 'harvested'):
                raise UserError(_("Cycle %s is closed: operations can no longer be completed.",
                                  op.cycle_id.name))
            farm = op.farm_id
            material = 0.0
            if op.product_id and op.qty:
                product = op.product_id.with_company(farm.company_id)
                op.stock_move_id = farm._do_stock_move(
                    product, op.qty, farm._get_store_location(),
                    product.property_stock_inventory, op.display_name)
                material = op.qty * product.standard_price
            op.write({'state': 'done', 'cost': material + op.labour_cost})
            op.activity_ids.action_feedback(feedback=_('Completed'))

    def action_cancel(self):
        self.write({'state': 'cancelled'})

    def action_reset(self):
        for op in self:
            if op.stock_move_id:
                raise UserError(_("This operation already consumed stock and cannot be reset."))
        self.write({'state': 'planned', 'cost': 0.0})

    @api.model
    def _cron_operation_reminders(self):
        limit = fields.Date.context_today(self) + timedelta(days=2)
        types = dict(OPERATION_TYPES)
        for op in self.search([('state', '=', 'planned'), ('date', '<=', limit),
                               ('reminder_sent', '=', False)]):
            user = op.user_id or op.farm_id.manager_id or self.env.ref('base.user_admin')
            op.activity_schedule(
                'mail.mail_activity_data_todo', date_deadline=op.date,
                summary=_('%(type)s: %(cycle)s', type=types.get(op.operation_type), cycle=op.cycle_id.name),
                note=op.note or '', user_id=user.id)
            op.reminder_sent = True


class FarmCropHarvest(models.Model):
    _name = 'farm.crop.harvest'
    _description = 'Crop Harvest'
    _inherit = ['mail.thread']
    _order = 'date desc, id desc'

    cycle_id = fields.Many2one('farm.crop.cycle', required=True, ondelete='restrict',
                               domain="[('state', '=', 'growing')]")
    field_id = fields.Many2one(related='cycle_id.field_id', store=True)
    crop_id = fields.Many2one(related='cycle_id.crop_id', store=True)
    farm_id = fields.Many2one(related='cycle_id.farm_id', store=True)
    company_id = fields.Many2one(related='farm_id.company_id', store=True)
    date = fields.Date(default=fields.Date.context_today, required=True)
    product_id = fields.Many2one('product.product', string='Harvest Product',
                                 compute='_compute_product', store=True, readonly=False)
    uom_id = fields.Many2one(related='product_id.uom_id')
    qty_harvested = fields.Float('Gross Harvest', required=True)
    qty_rejected = fields.Float('Rejects / Losses')
    qty_net = fields.Float('Net to Stock', compute='_compute_net', store=True)
    state = fields.Selection([('draft', 'Draft'), ('confirmed', 'Confirmed')],
                             default='draft', required=True, tracking=True)
    stock_move_id = fields.Many2one('stock.move', readonly=True, copy=False)
    note = fields.Char()

    @api.depends('cycle_id.crop_id.product_id')
    def _compute_product(self):
        for h in self:
            h.product_id = h.cycle_id.crop_id.product_id

    @api.depends('qty_harvested', 'qty_rejected')
    def _compute_net(self):
        for h in self:
            h.qty_net = h.qty_harvested - h.qty_rejected

    @api.depends('cycle_id.name', 'date')
    def _compute_display_name(self):
        for h in self:
            h.display_name = "%s / %s" % (h.cycle_id.name or '', h.date or '')

    @api.constrains('qty_harvested', 'qty_rejected')
    def _check_qty(self):
        for h in self:
            if h.qty_harvested < 0 or h.qty_rejected < 0:
                raise ValidationError(_("Quantities cannot be negative."))
            if h.qty_rejected > h.qty_harvested:
                raise ValidationError(_("Rejects cannot exceed the gross harvest."))

    def action_confirm(self):
        for h in self:
            if h.state != 'draft':
                continue
            cycle = h.cycle_id
            if cycle.state != 'growing':
                raise UserError(_("Harvests can only be recorded on a growing cycle."))
            if cycle.in_phi:
                raise UserError(_(
                    "Cycle %(cycle)s is within a pre-harvest interval until %(date)s. "
                    "Harvesting now would breach the label withdrawal period.",
                    cycle=cycle.name, date=cycle.phi_end_date))
            farm = h.farm_id
            h.state = 'confirmed'
            if h.qty_net > 0:
                h.stock_move_id = h._post_allocated_harvest(h.product_id, h.qty_net, 'Crop harvest %s' % h.id)

    def action_set_draft(self):
        for h in self:
            if h.stock_move_id:
                raise UserError(_("This harvest already created a stock move and cannot be reset."))
        self.write({'state': 'draft'})
