# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class FarmBreeding(models.Model):
    _name = 'farm.breeding'
    _description = 'Breeding / Service Record'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'service_date desc, id desc'

    name = fields.Char('Reference', default=lambda self: _('New'), copy=False, readonly=True)
    dam_id = fields.Many2one(
        'farm.animal', string='Dam (Female)', required=True, tracking=True,
        domain="[('sex', '=', 'female'), ('state', '=', 'active')]")
    sire_id = fields.Many2one(
        'farm.animal', string='Sire (Male)', tracking=True,
        domain="[('sex', '=', 'male'), ('species_id', '=', species_id)]")
    species_id = fields.Many2one(related='dam_id.species_id', store=True)
    farm_id = fields.Many2one(related='dam_id.farm_id', store=True)
    method = fields.Selection([('natural', 'Natural Mating'), ('ai', 'Artificial Insemination')],
                              default='natural', required=True)
    semen_ref = fields.Char('Semen / Straw Reference')
    service_date = fields.Date(default=fields.Date.context_today, required=True, tracking=True)
    gestation_days = fields.Integer(related='species_id.gestation_days')
    expected_delivery_date = fields.Date(compute='_compute_expected_delivery', store=True)
    pregnancy_check_date = fields.Date()
    delivery_date = fields.Date(tracking=True)
    born_alive = fields.Integer('Born Alive')
    stillborn = fields.Integer('Stillborn')
    state = fields.Selection(
        [('served', 'Served'), ('pregnant', 'Pregnant'), ('delivered', 'Delivered'),
         ('failed', 'Failed / Aborted')], default='served', required=True, tracking=True)
    offspring_ids = fields.One2many('farm.animal', 'birth_breeding_id', string='Offspring', readonly=True)
    note = fields.Text()

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('farm.breeding') or _('New')
        return super().create(vals_list)

    @api.depends('service_date', 'species_id.gestation_days')
    def _compute_expected_delivery(self):
        for rec in self:
            days = rec.species_id.gestation_days
            rec.expected_delivery_date = rec.service_date + timedelta(days=days) \
                if rec.service_date and days else False

    @api.constrains('dam_id', 'sire_id')
    def _check_parents(self):
        for rec in self:
            if rec.sire_id and rec.sire_id.species_id != rec.dam_id.species_id:
                raise ValidationError(_("Sire and dam must be of the same species."))

    def action_confirm_pregnancy(self):
        self.write({'state': 'pregnant', 'pregnancy_check_date': fields.Date.context_today(self)})

    def action_failed(self):
        self.write({'state': 'failed'})

    def action_deliver(self):
        self.write({'state': 'delivered', 'delivery_date': fields.Date.context_today(self)})

    def action_register_offspring(self):
        self.ensure_one()
        if self.state != 'delivered':
            raise UserError(_("Record the delivery first."))
        if self.offspring_ids:
            raise UserError(_("Offspring were already registered for this record."))
        if self.born_alive <= 0:
            raise UserError(_("Enter the number of animals born alive."))
        year = (self.delivery_date or fields.Date.context_today(self)).year
        vals_list = []
        for i in range(self.born_alive):
            vals_list.append({
                'tag_number': "%s/%s/%02d" % (self.dam_id.tag_number, year, i + 1),
                'species_id': self.species_id.id,
                'farm_id': self.farm_id.id,
                'housing_id': self.dam_id.housing_id.id,
                'breed': self.dam_id.breed,
                'sex': 'unknown',
                'origin': 'born',
                'birth_date': self.delivery_date,
                'dam_id': self.dam_id.id,
                'sire_id': self.sire_id.id,
                'birth_breeding_id': self.id,
            })
        self.env['farm.animal'].create(vals_list)
        return {
            'type': 'ir.actions.act_window', 'name': _('Offspring'), 'res_model': 'farm.animal',
            'view_mode': 'list,form', 'domain': [('birth_breeding_id', '=', self.id)],
        }

    @api.model
    def _cron_delivery_reminders(self):
        limit = fields.Date.context_today(self) + timedelta(days=7)
        for rec in self.search([('state', '=', 'pregnant'), ('expected_delivery_date', '<=', limit),
                                ('expected_delivery_date', '!=', False)]):
            if rec.activity_ids.filtered(lambda a: a.summary == _('Delivery expected')):
                continue
            user = rec.farm_id.manager_id or self.env.ref('base.user_admin')
            rec.activity_schedule(
                'mail.mail_activity_data_todo', date_deadline=rec.expected_delivery_date,
                summary=_('Delivery expected'),
                note=_('%s is due to deliver around %s.', rec.dam_id.display_name, rec.expected_delivery_date),
                user_id=user.id)
