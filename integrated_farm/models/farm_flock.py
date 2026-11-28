# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class FarmFlock(models.Model):
    _name = 'farm.flock'
    _description = 'Poultry Flock / Batch'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'start_date desc, id desc'

    name = fields.Char('Batch Code', default=lambda self: _('New'), copy=False, readonly=True)
    active = fields.Boolean(default=True)
    farm_id = fields.Many2one(
        'farm.farm', required=True, tracking=True,
        default=lambda self: self.env['farm.farm'].search([], limit=1))
    company_id = fields.Many2one(related='farm_id.company_id', store=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    housing_id = fields.Many2one('farm.housing', string='House / Coop',
                                 domain="[('farm_id', '=', farm_id)]", tracking=True)
    species_id = fields.Many2one(
        'farm.species', string='Bird Type', required=True, tracking=True,
        domain="[('category', '=', 'poultry')]")
    purpose = fields.Selection(related='species_id.purpose', store=True)
    breed = fields.Char(help="Strain / breed, e.g. Isa Brown, Cobb 500, Ross 308.")
    source = fields.Selection(
        [('purchased', 'Purchased (Day-old / Point-of-lay)'), ('hatchery', 'Own Hatchery')],
        default='purchased', required=True)
    hatchery_batch_id = fields.Many2one('farm.hatchery.batch', string='Hatchery Batch', copy=False)
    supplier_id = fields.Many2one('res.partner', string='Supplier')
    start_date = fields.Date('Placement Date', default=fields.Date.context_today, required=True,
                             tracking=True)
    end_date = fields.Date(copy=False)
    initial_qty = fields.Integer('Initial Birds', required=True, tracking=True)
    unit_cost = fields.Monetary('Cost per Bird')
    state = fields.Selection(
        [('draft', 'Draft'), ('active', 'Active'), ('closed', 'Closed')],
        default='draft', required=True, tracking=True)
    note = fields.Text()

    loss_ids = fields.One2many('farm.flock.loss', 'flock_id', string='Mortality & Culls')
    weight_ids = fields.One2many('farm.flock.weight', 'flock_id', string='Weight Samples')
    egg_ids = fields.One2many('farm.egg.production', 'flock_id', string='Egg Production')
    feed_ids = fields.One2many('farm.feed.log', 'flock_id', string='Feed Logs')
    health_ids = fields.One2many('farm.health.event', 'flock_id', string='Health Events')
    expense_ids = fields.One2many('farm.expense', 'flock_id', string='Expenses')
    sale_line_ids = fields.One2many('farm.sale.line', 'flock_id', string='Sales')

    # Quantities
    current_qty = fields.Integer('Current Birds', compute='_compute_quantities', store=True)
    mortality_qty = fields.Integer(compute='_compute_quantities', store=True)
    sold_qty = fields.Integer(compute='_compute_quantities', store=True)
    mortality_rate = fields.Float('Mortality %', compute='_compute_quantities', store=True)
    age_days = fields.Integer(compute='_compute_age')
    age_weeks = fields.Float(compute='_compute_age', digits=(6, 1))

    # Production KPIs
    total_eggs = fields.Integer(compute='_compute_egg_stats')
    avg_lay_rate = fields.Float('Avg Lay Rate %', compute='_compute_egg_stats')
    total_feed = fields.Float('Feed Used', compute='_compute_feed_stats')
    latest_avg_weight = fields.Float('Latest Avg Weight (kg)', compute='_compute_feed_stats')
    fcr = fields.Float('FCR', compute='_compute_feed_stats', digits=(6, 2),
                       help="Feed conversion ratio = feed used / live biomass (latest sample weight x live birds).")

    # Financials
    acquisition_cost = fields.Monetary(compute='_compute_financials')
    feed_cost = fields.Monetary(compute='_compute_financials')
    health_cost = fields.Monetary(compute='_compute_financials')
    other_cost = fields.Monetary(compute='_compute_financials')
    total_cost = fields.Monetary(compute='_compute_financials')
    revenue = fields.Monetary(compute='_compute_financials')
    profit = fields.Monetary(compute='_compute_financials')

    in_withdrawal = fields.Boolean(compute='_compute_withdrawal')

    _initial_positive = models.Constraint('CHECK(initial_qty >= 0)', 'Initial birds cannot be negative.')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('farm.flock') or _('New')
        return super().create(vals_list)

    @api.depends('initial_qty', 'loss_ids.qty', 'loss_ids.loss_type',
                 'sale_line_ids.qty', 'sale_line_ids.sale_state', 'sale_line_ids.sale_type')
    def _compute_quantities(self):
        for flock in self:
            lost = sum(flock.loss_ids.mapped('qty'))
            mortality = sum(flock.loss_ids.filtered(lambda l: l.loss_type == 'mortality').mapped('qty'))
            sold = sum(flock.sale_line_ids.filtered(
                lambda l: l.sale_type == 'bird' and l.sale_state in ('confirmed', 'invoiced')).mapped('qty'))
            flock.mortality_qty = mortality
            flock.sold_qty = int(sold)
            flock.current_qty = flock.initial_qty - lost - int(sold)
            flock.mortality_rate = (mortality / flock.initial_qty * 100.0) if flock.initial_qty else 0.0

    def _compute_age(self):
        today = fields.Date.context_today(self)
        for flock in self:
            end = flock.end_date or today
            days = (end - flock.start_date).days if flock.start_date else 0
            flock.age_days = max(days, 0)
            flock.age_weeks = max(days, 0) / 7.0

    @api.depends('egg_ids.total_eggs', 'egg_ids.birds_count')
    def _compute_egg_stats(self):
        for flock in self:
            total = sum(flock.egg_ids.mapped('total_eggs'))
            bird_days = sum(flock.egg_ids.mapped('birds_count'))
            flock.total_eggs = total
            flock.avg_lay_rate = (total / bird_days * 100.0) if bird_days else 0.0

    @api.depends('feed_ids.qty', 'feed_ids.state', 'weight_ids.avg_weight', 'weight_ids.date', 'current_qty')
    def _compute_feed_stats(self):
        for flock in self:
            flock.total_feed = sum(flock.feed_ids.filtered(lambda f: f.state == 'done').mapped('qty'))
            weights = flock.weight_ids.sorted(lambda w: (w.date, w.id))
            flock.latest_avg_weight = weights[-1].avg_weight if weights else 0.0
            biomass = flock.latest_avg_weight * flock.current_qty
            flock.fcr = (flock.total_feed / biomass) if biomass > 0 else 0.0

    @api.depends('initial_qty', 'unit_cost', 'feed_ids.cost', 'feed_ids.state',
                 'health_ids.cost', 'health_ids.state', 'expense_ids.amount', 'expense_ids.state',
                 'sale_line_ids.subtotal', 'sale_line_ids.sale_state')
    def _compute_financials(self):
        for flock in self:
            flock.acquisition_cost = flock.initial_qty * flock.unit_cost
            flock.feed_cost = sum(flock.feed_ids.filtered(lambda x: x.state == 'done').mapped('cost'))
            flock.health_cost = sum(flock.health_ids.filtered(lambda x: x.state == 'done').mapped('cost'))
            flock.other_cost = sum(flock.expense_ids.filtered(
                lambda x: x.state in ('confirmed', 'billed')).mapped('amount'))
            flock.total_cost = (flock.acquisition_cost + flock.feed_cost
                                + flock.health_cost + flock.other_cost)
            flock.revenue = sum(flock.sale_line_ids.filtered(
                lambda x: x.sale_state in ('confirmed', 'invoiced')).mapped('subtotal'))
            flock.profit = flock.revenue - flock.total_cost

    @api.depends('health_ids.state', 'health_ids.withdrawal_end_date')
    def _compute_withdrawal(self):
        today = fields.Date.context_today(self)
        for flock in self:
            flock.in_withdrawal = any(
                e.state == 'done' and e.withdrawal_end_date and e.withdrawal_end_date >= today
                for e in flock.health_ids)

    # ---- Actions ----
    def action_start(self):
        for flock in self:
            if flock.initial_qty <= 0:
                raise UserError(_("Set the initial number of birds first."))
        self.write({'state': 'active'})

    def action_close(self):
        self.write({'state': 'closed', 'end_date': fields.Date.context_today(self)})

    def action_reset_draft(self):
        self.write({'state': 'draft', 'end_date': False})

    def action_generate_vaccination_plan(self):
        created = 0
        for flock in self:
            schedules = self.env['farm.vaccination.schedule'].search(
                [('species_ids', 'in', flock.species_id.id)])
            created += len(schedules._generate_events(
                flock, 'flock_id', flock.start_date, flock.current_qty))
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'title': _('Vaccination plan'),
                       'message': _('%s upcoming health task(s) created.', created),
                       'type': 'success', 'sticky': False},
        }


class FarmFlockLoss(models.Model):
    _name = 'farm.flock.loss'
    _description = 'Flock Mortality / Cull'
    _order = 'date desc, id desc'

    flock_id = fields.Many2one('farm.flock', required=True, ondelete='cascade')
    farm_id = fields.Many2one(related='flock_id.farm_id', store=True)
    date = fields.Date(default=fields.Date.context_today, required=True)
    loss_type = fields.Selection(
        [('mortality', 'Mortality'), ('cull', 'Cull'), ('missing', 'Missing / Predation')],
        default='mortality', required=True)
    qty = fields.Integer('Birds', required=True, default=1)
    cause = fields.Char()
    note = fields.Char()

    @api.constrains('qty')
    def _check_qty(self):
        for rec in self:
            if rec.qty <= 0:
                raise ValidationError(_("Quantity must be positive."))
            if rec.flock_id.current_qty < 0:
                raise ValidationError(_("Losses exceed the number of birds in flock %s.", rec.flock_id.name))


class FarmFlockWeight(models.Model):
    _name = 'farm.flock.weight'
    _description = 'Flock Weight Sample'
    _order = 'date desc, id desc'

    flock_id = fields.Many2one('farm.flock', required=True, ondelete='cascade')
    date = fields.Date(default=fields.Date.context_today, required=True)
    sample_size = fields.Integer(default=10)
    avg_weight = fields.Float('Average Weight (kg)', required=True, digits=(8, 3))
    note = fields.Char()
