# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError

EVENT_TYPES = [
    ('vaccination', 'Vaccination'), ('deworming', 'Deworming / Parasite Control'),
    ('treatment', 'Treatment'), ('checkup', 'Vet Check-up'), ('other', 'Other'),
]
ROUTES = [
    ('injection', 'Injection (SC / IM)'), ('oral', 'Oral / Drench'), ('water', 'Drinking Water'),
    ('eye_drop', 'Eye / Nasal Drop'), ('spray', 'Spray'), ('topical', 'Topical / Pour-on'),
    ('wing_web', 'Wing Web'), ('other', 'Other'),
]


class FarmVaccinationSchedule(models.Model):
    _name = 'farm.vaccination.schedule'
    _description = 'Vaccination / Health Protocol'
    _order = 'sequence, age_days, id'

    name = fields.Char('Protocol Step', required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    event_type = fields.Selection(EVENT_TYPES, default='vaccination', required=True)
    species_ids = fields.Many2many('farm.species', string='Applies To', required=True)
    age_days = fields.Integer('Age (days)', required=True,
                              help="Days after birth (animals) or placement (flocks).")
    repeat_every_days = fields.Integer('Repeat Every (days)')
    repeat_count = fields.Integer('Number of Repeats')
    product_id = fields.Many2one(
        'product.product', string='Vaccine / Medication',
        domain="[('farm_product_type', 'in', ('vaccine', 'medication'))]")
    dose_per_head = fields.Float('Dose per Head')
    route = fields.Selection(ROUTES)
    note = fields.Text()

    def _generate_events(self, target, field_name, start_date, heads=1):
        """Create planned health events for `target` (animal or flock). Past dates are skipped."""
        Event = self.env['farm.health.event']
        today = fields.Date.context_today(self)
        vals_list = []
        for sch in self:
            if sch.repeat_every_days and sch.repeat_count:
                offsets = [sch.age_days + sch.repeat_every_days * i for i in range(sch.repeat_count + 1)]
            else:
                offsets = [sch.age_days]
            for offset in offsets:
                due = start_date + timedelta(days=offset)
                if due < today:
                    continue
                if Event.search_count([(field_name, '=', target.id),
                                       ('schedule_id', '=', sch.id), ('date', '=', due)]):
                    continue
                vals_list.append({
                    field_name: target.id,
                    'schedule_id': sch.id,
                    'event_type': sch.event_type,
                    'date': due,
                    'product_id': sch.product_id.id,
                    'qty': sch.dose_per_head * heads if sch.product_id else 0.0,
                    'route': sch.route,
                    'note': sch.name,
                    'state': 'planned',
                })
        return Event.create(vals_list)


class FarmHealthEvent(models.Model):
    _name = 'farm.health.event'
    _description = 'Health Event (Vaccination / Treatment)'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    event_type = fields.Selection(EVENT_TYPES, default='vaccination', required=True, tracking=True)
    date = fields.Date(default=fields.Date.context_today, required=True, tracking=True)
    state = fields.Selection(
        [('planned', 'Planned'), ('done', 'Done'), ('cancelled', 'Cancelled')],
        default='planned', required=True, tracking=True)
    animal_id = fields.Many2one('farm.animal', ondelete='cascade')
    flock_id = fields.Many2one('farm.flock', ondelete='cascade')
    target_name = fields.Char(compute='_compute_target_name')
    farm_id = fields.Many2one('farm.farm', compute='_compute_farm', store=True, readonly=False)
    company_id = fields.Many2one(related='farm_id.company_id', store=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    schedule_id = fields.Many2one('farm.vaccination.schedule', string='Protocol Step', copy=False)
    product_id = fields.Many2one(
        'product.product', string='Vaccine / Medication',
        domain="[('farm_product_type', 'in', ('vaccine', 'medication'))]")
    qty = fields.Float('Quantity Used')
    uom_id = fields.Many2one(related='product_id.uom_id')
    route = fields.Selection(ROUTES)
    diagnosis = fields.Char()
    vet_id = fields.Many2one('res.partner', string='Vet / Administered By')
    batch_no = fields.Char('Vaccine Batch No.')
    withdrawal_end_date = fields.Date(compute='_compute_withdrawal', store=True)
    cost = fields.Monetary(readonly=True, copy=False)
    stock_move_id = fields.Many2one('stock.move', readonly=True, copy=False)
    reminder_sent = fields.Boolean(copy=False)
    is_overdue = fields.Boolean(compute='_compute_overdue')
    note = fields.Text()

    @api.depends('animal_id', 'flock_id')
    def _compute_farm(self):
        for ev in self:
            ev.farm_id = ev.animal_id.farm_id or ev.flock_id.farm_id or ev.farm_id

    @api.depends('animal_id', 'flock_id', 'event_type')
    def _compute_target_name(self):
        for ev in self:
            ev.target_name = (ev.animal_id.display_name or ev.flock_id.name or '')

    @api.depends('target_name', 'event_type', 'date')
    def _compute_display_name(self):
        types = dict(EVENT_TYPES)
        for ev in self:
            ev.display_name = "%s - %s" % (types.get(ev.event_type, ''), ev.target_name)

    @api.depends('state', 'date', 'product_id.farm_withdrawal_days')
    def _compute_withdrawal(self):
        for ev in self:
            days = ev.product_id.farm_withdrawal_days
            ev.withdrawal_end_date = ev.date + timedelta(days=days) \
                if ev.state == 'done' and days and ev.date else False

    def _compute_overdue(self):
        today = fields.Date.context_today(self)
        for ev in self:
            ev.is_overdue = ev.state == 'planned' and ev.date and ev.date < today

    @api.constrains('animal_id', 'flock_id')
    def _check_target(self):
        for ev in self:
            if bool(ev.animal_id) == bool(ev.flock_id):
                raise ValidationError(_("Select either an animal or a flock (not both)."))

    @api.constrains('qty')
    def _check_qty(self):
        for ev in self:
            if ev.qty < 0:
                raise ValidationError(_("Quantity cannot be negative."))

    def action_done(self):
        for ev in self:
            if ev.state != 'planned':
                continue
            farm = ev.farm_id
            cost = 0.0
            if ev.product_id and ev.qty:
                product = ev.product_id.with_company(farm.company_id)
                ev.stock_move_id = farm._do_stock_move(
                    product, ev.qty, farm._get_store_location(),
                    product.property_stock_inventory, ev.display_name)
                cost = ev.qty * product.standard_price
            ev.write({'state': 'done', 'cost': cost})
            ev.activity_ids.action_feedback(feedback=_('Completed'))

    def action_cancel(self):
        self.write({'state': 'cancelled'})

    def action_reset(self):
        for ev in self:
            if ev.stock_move_id:
                raise UserError(_("This event already consumed stock and cannot be reset."))
        self.write({'state': 'planned'})

    @api.model
    def _cron_health_reminders(self):
        limit = fields.Date.context_today(self) + timedelta(days=3)
        events = self.search([('state', '=', 'planned'), ('date', '<=', limit),
                              ('reminder_sent', '=', False)])
        for ev in events:
            user = ev.farm_id.manager_id or self.env.ref('base.user_admin')
            ev.activity_schedule(
                'mail.mail_activity_data_todo', date_deadline=ev.date,
                summary=_('%s due: %s', dict(EVENT_TYPES).get(ev.event_type), ev.target_name),
                note=ev.note or '', user_id=user.id)
            ev.reminder_sent = True
