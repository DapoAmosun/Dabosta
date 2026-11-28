# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class FarmEggProduction(models.Model):
    _name = 'farm.egg.production'
    _description = 'Egg Collection'
    _inherit = ['mail.thread']
    _order = 'date desc, id desc'

    flock_id = fields.Many2one(
        'farm.flock', required=True, domain="[('state', '=', 'active')]", ondelete='restrict')
    farm_id = fields.Many2one(related='flock_id.farm_id', store=True)
    date = fields.Date(default=fields.Date.context_today, required=True)
    birds_count = fields.Integer(
        'Birds in Flock', compute='_compute_birds_count', store=True, readonly=False)
    qty_small = fields.Integer('Small')
    qty_medium = fields.Integer('Medium')
    qty_large = fields.Integer('Large')
    qty_cracked = fields.Integer('Cracked / Broken')
    good_eggs = fields.Integer('Good Eggs', compute='_compute_totals', store=True)
    total_eggs = fields.Integer('Total Eggs', compute='_compute_totals', store=True)
    lay_rate = fields.Float('Lay Rate %', compute='_compute_totals', store=True)
    state = fields.Selection([('draft', 'Draft'), ('confirmed', 'Confirmed')],
                             default='draft', required=True, tracking=True)
    stock_move_id = fields.Many2one('stock.move', readonly=True, copy=False)
    note = fields.Char()
    product_id = fields.Many2one(
        'product.product', string='Egg Product', tracking=True,
        domain="[('is_storable', '=', True), ('type', '=', 'consu')]",
        help='Defaults to the farm egg product; select another inventory-tracked egg product if needed.')

    @api.onchange('flock_id')
    def _onchange_egg_flock(self):
        self.product_id = self.flock_id.farm_id.egg_product_id

    @api.depends('flock_id')
    def _compute_birds_count(self):
        for rec in self:
            rec.birds_count = rec.flock_id.current_qty

    @api.depends('qty_small', 'qty_medium', 'qty_large', 'qty_cracked', 'birds_count')
    def _compute_totals(self):
        for rec in self:
            rec.good_eggs = rec.qty_small + rec.qty_medium + rec.qty_large
            rec.total_eggs = rec.good_eggs + rec.qty_cracked
            rec.lay_rate = (rec.total_eggs / rec.birds_count * 100.0) if rec.birds_count else 0.0

    @api.depends('flock_id.name', 'date')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = "%s / %s" % (rec.flock_id.name or '', rec.date or '')

    @api.constrains('qty_small', 'qty_medium', 'qty_large', 'qty_cracked')
    def _check_qty(self):
        for rec in self:
            if min(rec.qty_small, rec.qty_medium, rec.qty_large, rec.qty_cracked) < 0:
                raise ValidationError(_("Egg quantities cannot be negative."))

    def action_confirm(self):
        for rec in self:
            if rec.state != 'draft':
                continue
            farm = rec.farm_id
            product = rec.product_id or farm.egg_product_id
            if rec.good_eggs:
                if not product:
                    raise UserError(_('No Egg Product is configured for farm %s. Select an Egg Product on this collection or configure the farm.') % farm.display_name)
                if product.type != 'consu' or not product.is_storable:
                    raise UserError(_('Product %s must be Goods with Track Inventory enabled.') % product.display_name)
                if product.uom_id != self.env.ref('uom.product_uom_unit'):
                    raise UserError(_('Egg product %s must use Units.') % product.display_name)
                move = rec._post_allocated_harvest(product, rec.good_eggs, 'Egg collection %s' % rec.id)
                rec.write({'product_id': product.id, 'state': 'confirmed', 'stock_move_id': move.id})
            else:
                rec.state = 'confirmed'

    def action_set_draft(self):
        for rec in self:
            if rec.stock_move_id:
                raise UserError(_("This collection already created a stock move and cannot be reset."))
        self.write({'state': 'draft'})


class FarmHatcheryBatch(models.Model):
    _name = 'farm.hatchery.batch'
    _description = 'Hatchery / Incubation Batch'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'set_date desc, id desc'

    name = fields.Char('Batch', default=lambda self: _('New'), copy=False, readonly=True)
    farm_id = fields.Many2one(
        'farm.farm', required=True, tracking=True,
        default=lambda self: self.env['farm.farm'].search([], limit=1))
    company_id = fields.Many2one(related='farm_id.company_id', store=True)
    species_id = fields.Many2one(
        'farm.species', string='Bird Type', required=True, domain="[('category', '=', 'poultry')]")
    parent_flock_id = fields.Many2one(
        'farm.flock', string='Parent Flock (Breeders)', domain="[('farm_id', '=', farm_id)]")
    incubator = fields.Char(string='Incubator / Setter')
    set_date = fields.Date(default=fields.Date.context_today, required=True)
    incubation_days = fields.Integer(related='species_id.incubation_days')
    expected_hatch_date = fields.Date(compute='_compute_expected_hatch', store=True)
    actual_hatch_date = fields.Date(copy=False)
    eggs_set = fields.Integer(required=True, tracking=True)
    infertile_eggs = fields.Integer('Infertile (candling)')
    dead_in_shell = fields.Integer('Dead in Shell')
    chicks_hatched = fields.Integer('Chicks Hatched')
    culled_chicks = fields.Integer('Culled Chicks')
    chicks_viable = fields.Integer('Viable Chicks', compute='_compute_rates', store=True)
    fertility_rate = fields.Float('Fertility %', compute='_compute_rates', store=True)
    hatch_rate = fields.Float('Hatch % (of set)', compute='_compute_rates', store=True)
    hatch_of_fertile = fields.Float('Hatch % (of fertile)', compute='_compute_rates', store=True)
    state = fields.Selection(
        [('draft', 'Draft'), ('incubating', 'Incubating'), ('hatched', 'Hatched'),
         ('cancelled', 'Cancelled')], default='draft', required=True, tracking=True)
    flock_id = fields.Many2one('farm.flock', string='Resulting Flock', readonly=True, copy=False)
    note = fields.Text()

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('farm.hatchery.batch') or _('New')
        return super().create(vals_list)

    @api.depends('set_date', 'species_id.incubation_days')
    def _compute_expected_hatch(self):
        for batch in self:
            days = batch.species_id.incubation_days
            batch.expected_hatch_date = batch.set_date + timedelta(days=days) \
                if batch.set_date and days else False

    @api.depends('eggs_set', 'infertile_eggs', 'chicks_hatched', 'culled_chicks')
    def _compute_rates(self):
        for batch in self:
            fertile = batch.eggs_set - batch.infertile_eggs
            batch.chicks_viable = batch.chicks_hatched - batch.culled_chicks
            batch.fertility_rate = (fertile / batch.eggs_set * 100.0) if batch.eggs_set else 0.0
            batch.hatch_rate = (batch.chicks_hatched / batch.eggs_set * 100.0) if batch.eggs_set else 0.0
            batch.hatch_of_fertile = (batch.chicks_hatched / fertile * 100.0) if fertile > 0 else 0.0

    @api.constrains('eggs_set', 'infertile_eggs', 'chicks_hatched', 'culled_chicks')
    def _check_numbers(self):
        for batch in self:
            if batch.infertile_eggs + batch.chicks_hatched > batch.eggs_set:
                raise ValidationError(_("Infertile eggs plus hatched chicks cannot exceed eggs set."))
            if batch.culled_chicks > batch.chicks_hatched:
                raise ValidationError(_("Culled chicks cannot exceed hatched chicks."))

    def action_start(self):
        for batch in self:
            if batch.eggs_set <= 0:
                raise UserError(_("Enter the number of eggs set."))
        self.write({'state': 'incubating'})

    def action_hatch(self):
        self.write({'state': 'hatched', 'actual_hatch_date': fields.Date.context_today(self)})

    def action_cancel(self):
        self.write({'state': 'cancelled'})

    def action_reset(self):
        self.write({'state': 'draft'})

    def action_create_flock(self):
        self.ensure_one()
        if self.state != 'hatched':
            raise UserError(_("Mark the batch as hatched first."))
        if self.flock_id:
            raise UserError(_("A flock was already created from this batch."))
        if self.chicks_viable <= 0:
            raise UserError(_("There are no viable chicks to place."))
        flock = self.env['farm.flock'].create({
            'farm_id': self.farm_id.id,
            'species_id': self.species_id.id,
            'source': 'hatchery',
            'hatchery_batch_id': self.id,
            'start_date': self.actual_hatch_date or fields.Date.context_today(self),
            'initial_qty': self.chicks_viable,
        })
        self.flock_id = flock
        return {
            'type': 'ir.actions.act_window', 'res_model': 'farm.flock',
            'res_id': flock.id, 'view_mode': 'form', 'target': 'current',
        }
