# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class FarmAnimal(models.Model):
    _name = 'farm.animal'
    _description = 'Livestock Animal'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _rec_name = 'tag_number'
    _order = 'tag_number'

    tag_number = fields.Char('Tag / ID', required=True, copy=False, tracking=True)
    name = fields.Char('Name / Nickname')
    active = fields.Boolean(default=True)
    image_1920 = fields.Image()
    image_128 = fields.Image(related='image_1920', max_width=128, max_height=128, store=True)
    farm_id = fields.Many2one(
        'farm.farm', required=True, tracking=True,
        default=lambda self: self.env['farm.farm'].search([], limit=1))
    company_id = fields.Many2one(related='farm_id.company_id', store=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    housing_id = fields.Many2one('farm.housing', string='Pen / Location',
                                 domain="[('farm_id', '=', farm_id)]", tracking=True)
    species_id = fields.Many2one(
        'farm.species', required=True, tracking=True,
        domain="[('category', '=', 'livestock')]")
    breed = fields.Char()
    sex = fields.Selection(
        [('female', 'Female'), ('male', 'Male'), ('unknown', 'Unknown')],
        default='female', required=True)
    birth_date = fields.Date(tracking=True)
    age_months = fields.Integer(compute='_compute_age', string='Age (months)')
    origin = fields.Selection([('born', 'Born on Farm'), ('purchased', 'Purchased')],
                              default='purchased', required=True)
    purchase_date = fields.Date()
    purchase_cost = fields.Monetary()
    supplier_id = fields.Many2one('res.partner', string='Supplier')
    dam_id = fields.Many2one('farm.animal', string='Dam (Mother)', domain="[('sex', '=', 'female')]")
    sire_id = fields.Many2one('farm.animal', string='Sire (Father)', domain="[('sex', '=', 'male')]")
    birth_breeding_id = fields.Many2one('farm.breeding', string='Birth Record', copy=False)
    state = fields.Selection(
        [('active', 'Active'), ('sold', 'Sold'), ('dead', 'Dead'), ('culled', 'Culled')],
        default='active', required=True, tracking=True)
    exit_date = fields.Date(copy=False)
    exit_reason = fields.Char(copy=False)
    note = fields.Text()

    weight_ids = fields.One2many('farm.animal.weight', 'animal_id', string='Weights')
    current_weight = fields.Float(compute='_compute_weight', store=True, string='Current Weight (kg)')
    avg_daily_gain = fields.Float(compute='_compute_weight', store=True, string='ADG (kg/day)',
                                  digits=(8, 3))
    health_ids = fields.One2many('farm.health.event', 'animal_id', string='Health Events')
    breeding_ids = fields.One2many('farm.breeding', 'dam_id', string='Breeding Records')
    milk_ids = fields.One2many('farm.milk.record', 'animal_id', string='Milk Records')
    offspring_ids = fields.One2many('farm.animal', 'dam_id', string='Offspring')
    offspring_count = fields.Integer(compute='_compute_offspring')
    is_pregnant = fields.Boolean(compute='_compute_pregnant', store=True)
    in_withdrawal = fields.Boolean(compute='_compute_withdrawal')

    _tag_uniq = models.Constraint(
        'unique(tag_number, company_id)', 'The tag number must be unique per company.')

    @api.depends('birth_date')
    def _compute_age(self):
        today = fields.Date.context_today(self)
        for animal in self:
            if animal.birth_date:
                delta = relativedelta(today, animal.birth_date)
                animal.age_months = delta.years * 12 + delta.months
            else:
                animal.age_months = 0

    @api.depends('weight_ids.weight', 'weight_ids.date')
    def _compute_weight(self):
        for animal in self:
            weights = animal.weight_ids.sorted(lambda w: (w.date, w.id))
            animal.current_weight = weights[-1].weight if weights else 0.0
            adg = 0.0
            if len(weights) > 1:
                days = (weights[-1].date - weights[0].date).days
                if days > 0:
                    adg = (weights[-1].weight - weights[0].weight) / days
            animal.avg_daily_gain = adg

    @api.depends('offspring_ids')
    def _compute_offspring(self):
        for animal in self:
            animal.offspring_count = len(animal.offspring_ids)

    @api.depends('breeding_ids.state')
    def _compute_pregnant(self):
        for animal in self:
            animal.is_pregnant = any(b.state == 'pregnant' for b in animal.breeding_ids)

    @api.depends('health_ids.state', 'health_ids.withdrawal_end_date')
    def _compute_withdrawal(self):
        today = fields.Date.context_today(self)
        for animal in self:
            animal.in_withdrawal = any(
                e.state == 'done' and e.withdrawal_end_date and e.withdrawal_end_date >= today
                for e in animal.health_ids)

    @api.constrains('dam_id', 'sire_id')
    def _check_parents(self):
        for animal in self:
            if animal.dam_id == animal or animal.sire_id == animal:
                raise ValidationError(_("An animal cannot be its own parent."))

    # ---- Actions ----
    def _set_exit(self, state, reason):
        for animal in self:
            animal.write({'state': state, 'exit_reason': reason, 'exit_date': fields.Date.context_today(self)})
            animal.message_post(body=_("Marked as %s.", dict(self._fields['state'].selection)[state]))

    def action_mark_dead(self):
        self._set_exit('dead', _('Died'))

    def action_mark_culled(self):
        self._set_exit('culled', _('Culled'))

    def action_reactivate(self):
        self.write({'state': 'active', 'exit_date': False, 'exit_reason': False})

    def action_generate_vaccination_plan(self):
        created = 0
        for animal in self:
            if not animal.birth_date:
                raise UserError(_("Set the birth date of %s first.", animal.display_name))
            schedules = self.env['farm.vaccination.schedule'].search(
                [('species_ids', 'in', animal.species_id.id)])
            created += len(schedules._generate_events(animal, 'animal_id', animal.birth_date, 1))
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'title': _('Vaccination plan'),
                       'message': _('%s upcoming health task(s) created.', created),
                       'type': 'success', 'sticky': False},
        }


class FarmAnimalWeight(models.Model):
    _name = 'farm.animal.weight'
    _description = 'Animal Weight Record'
    _order = 'date desc, id desc'

    animal_id = fields.Many2one('farm.animal', required=True, ondelete='cascade')
    date = fields.Date(default=fields.Date.context_today, required=True)
    weight = fields.Float('Weight (kg)', required=True)
    note = fields.Char()

    @api.constrains('weight')
    def _check_weight(self):
        for rec in self:
            if rec.weight <= 0:
                raise ValidationError(_("Weight must be positive."))


class FarmMilkRecord(models.Model):
    _name = 'farm.milk.record'
    _description = 'Milk Yield Record'
    _order = 'date desc, id desc'

    animal_id = fields.Many2one(
        'farm.animal', required=True, ondelete='cascade',
        domain="[('sex', '=', 'female'), ('state', '=', 'active')]")
    farm_id = fields.Many2one(related='animal_id.farm_id', store=True)
    date = fields.Date(default=fields.Date.context_today, required=True)
    session = fields.Selection(
        [('morning', 'Morning'), ('afternoon', 'Afternoon'), ('evening', 'Evening')],
        default='morning', required=True)
    liters = fields.Float('Yield (L)', required=True)
    fat_percent = fields.Float('Fat %')
    note = fields.Char()
