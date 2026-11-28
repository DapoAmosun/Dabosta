# -*- coding: utf-8 -*-
from odoo import Command, api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class FarmExpenseCategory(models.Model):
    _name = 'farm.expense.category'
    _description = 'Farm Expense Category'
    _order = 'name'

    name = fields.Char(required=True, translate=True)
    account_id = fields.Many2one(
        'account.account', string='Expense Account',
        domain="[('account_type', 'in', ('expense', 'expense_direct_cost', 'expense_depreciation'))]",
        help="Account used on the vendor bill line.")
    active = fields.Boolean(default=True)


class FarmExpense(models.Model):
    _name = 'farm.expense'
    _description = 'Farm Expense'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    name = fields.Char('Reference', default=lambda self: _('New'), copy=False, readonly=True)
    description = fields.Char(required=True)
    date = fields.Date(default=fields.Date.context_today, required=True, tracking=True)
    farm_id = fields.Many2one(
        'farm.farm', required=True, tracking=True,
        default=lambda self: self.env['farm.farm'].search([], limit=1))
    company_id = fields.Many2one(related='farm_id.company_id', store=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    category_id = fields.Many2one('farm.expense.category', required=True)
    partner_id = fields.Many2one('res.partner', string='Vendor')
    amount = fields.Monetary('Amount (excl. tax)', required=True, tracking=True)
    tax_ids = fields.Many2many('account.tax', string='Taxes',
                               domain="[('type_tax_use', '=', 'purchase')]")
    flock_id = fields.Many2one('farm.flock', string='Flock / Batch',
                               domain="[('farm_id', '=', farm_id)]")
    animal_id = fields.Many2one('farm.animal', string='Animal',
                                domain="[('farm_id', '=', farm_id)]")
    cycle_id = fields.Many2one('farm.crop.cycle', string='Crop Cycle',
                               domain="[('farm_id', '=', farm_id)]")
    state = fields.Selection(
        [('draft', 'Draft'), ('confirmed', 'Confirmed'), ('billed', 'Billed'),
         ('cancelled', 'Cancelled')], default='draft', required=True, tracking=True)
    move_id = fields.Many2one('account.move', string='Vendor Bill', readonly=True, copy=False)
    payment_state = fields.Selection(related='move_id.payment_state')
    note = fields.Text()

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('farm.expense') or _('New')
        return super().create(vals_list)

    @api.constrains('amount')
    def _check_amount(self):
        for rec in self:
            if rec.amount < 0:
                raise ValidationError(_("The amount cannot be negative."))

    def action_confirm(self):
        self.filtered(lambda e: e.state == 'draft').write({'state': 'confirmed'})

    def action_cancel(self):
        for rec in self:
            if rec.state == 'billed':
                raise UserError(_("Cancel the vendor bill first."))
        self.write({'state': 'cancelled'})

    def action_reset(self):
        self.filtered(lambda e: e.state == 'cancelled').write({'state': 'draft'})

    def action_create_bill(self):
        for rec in self:
            if rec.state != 'confirmed':
                raise UserError(_("Only confirmed expenses can be billed."))
            if not rec.partner_id:
                raise UserError(_("Set a vendor on %s to create a vendor bill.", rec.name))
            account = rec.category_id.account_id
            if not account:
                raise UserError(_("Set an expense account on category %s.", rec.category_id.name))
            move = self.env['account.move'].create({
                'move_type': 'in_invoice',
                'partner_id': rec.partner_id.id,
                'invoice_date': rec.date,
                'ref': rec.name,
                'invoice_origin': rec.name,
                'company_id': rec.company_id.id,
                'invoice_line_ids': [Command.create({
                    'name': rec.description,
                    'quantity': 1,
                    'price_unit': rec.amount,
                    'account_id': account.id,
                    'tax_ids': [Command.set(rec.tax_ids.ids)],
                })],
            })
            rec.write({'move_id': move.id, 'state': 'billed'})

    def action_view_bill(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'res_model': 'account.move',
            'res_id': self.move_id.id, 'view_mode': 'form',
        }


class FarmSale(models.Model):
    _name = 'farm.sale'
    _description = 'Farm Sale'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    name = fields.Char('Reference', default=lambda self: _('New'), copy=False, readonly=True)
    date = fields.Date(default=fields.Date.context_today, required=True, tracking=True)
    farm_id = fields.Many2one(
        'farm.farm', required=True, tracking=True,
        default=lambda self: self.env['farm.farm'].search([], limit=1))
    company_id = fields.Many2one(related='farm_id.company_id', store=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    partner_id = fields.Many2one('res.partner', string='Customer', tracking=True)
    line_ids = fields.One2many('farm.sale.line', 'sale_id', string='Lines', copy=True)
    amount_untaxed = fields.Monetary(compute='_compute_amount', store=True)
    state = fields.Selection(
        [('draft', 'Draft'), ('confirmed', 'Confirmed'), ('invoiced', 'Invoiced'),
         ('cancelled', 'Cancelled')], default='draft', required=True, tracking=True)
    move_id = fields.Many2one('account.move', string='Invoice', readonly=True, copy=False)
    payment_state = fields.Selection(related='move_id.payment_state')
    note = fields.Text()

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('farm.sale') or _('New')
        return super().create(vals_list)

    @api.depends('line_ids.subtotal')
    def _compute_amount(self):
        for sale in self:
            sale.amount_untaxed = sum(sale.line_ids.mapped('subtotal'))

    def action_confirm(self):
        for sale in self:
            if sale.state != 'draft':
                continue
            if not sale.line_ids:
                raise UserError(_("Add at least one line."))
            flock_qty = {}
            for line in sale.line_ids:
                line._check_sellable()
                if line.sale_type == 'bird':
                    flock_qty[line.flock_id] = flock_qty.get(line.flock_id, 0) + line.qty
            for flock, qty in flock_qty.items():
                if qty > flock.current_qty:
                    raise UserError(_("Flock %(flock)s only has %(qty)s birds left.",
                                      flock=flock.name, qty=flock.current_qty))
            for line in sale.line_ids:
                line._deliver()
            sale.state = 'confirmed'

    def action_cancel(self):
        for sale in self:
            if sale.state != 'draft':
                raise UserError(_("Only draft sales can be cancelled."))
        self.write({'state': 'cancelled'})

    def action_reset(self):
        self.filtered(lambda s: s.state == 'cancelled').write({'state': 'draft'})

    def action_create_invoice(self):
        self.ensure_one()
        if self.state != 'confirmed':
            raise UserError(_("Confirm the sale before invoicing."))
        if not self.partner_id:
            raise UserError(_("Set a customer first."))
        lines = []
        for line in self.line_ids:
            vals = {
                'name': line.name or line.product_id.display_name or _('Farm sale'),
                'quantity': line.qty,
                'price_unit': line.price_unit,
                'farm_flock_id': line.flock_id.id,
                'farm_animal_id': line.animal_id.id,
                'farm_cycle_id': line.cycle_id.id,
                'farm_legacy_sale_line_id': line.id,
            }
            if line.product_id:
                vals['product_id'] = line.product_id.id
            elif self.farm_id.income_account_id:
                vals['account_id'] = self.farm_id.income_account_id.id
            if line.tax_ids or not line.product_id:
                vals['tax_ids'] = [Command.set(line.tax_ids.ids)]
            lines.append(Command.create(vals))
        move = self.env['account.move'].create({
            'move_type': 'out_invoice',
            'partner_id': self.partner_id.id,
            'invoice_date': self.date,
            'invoice_origin': self.name,
            'company_id': self.company_id.id,
            'invoice_line_ids': lines,
        })
        self.write({'move_id': move.id, 'state': 'invoiced'})
        return self.action_view_invoice()

    def action_view_invoice(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'res_model': 'account.move',
            'res_id': self.move_id.id, 'view_mode': 'form',
        }


class FarmSaleLine(models.Model):
    _name = 'farm.sale.line'
    _description = 'Farm Sale Line'
    _order = 'sale_id, id'

    sale_id = fields.Many2one('farm.sale', required=True, ondelete='cascade')
    sale_state = fields.Selection(related='sale_id.state', store=True)
    date = fields.Date(related='sale_id.date', store=True)
    farm_id = fields.Many2one(related='sale_id.farm_id', store=True)
    partner_id = fields.Many2one(related='sale_id.partner_id', store=True)
    currency_id = fields.Many2one(related='sale_id.currency_id')
    sale_type = fields.Selection(
        [('animal', 'Livestock'), ('bird', 'Birds'), ('egg', 'Eggs'), ('crop', 'Crops'),
         ('other', 'Other Produce / Product')],
        default='animal', required=True)
    animal_id = fields.Many2one('farm.animal', domain="[('farm_id', '=', farm_id), ('state', '=', 'active')]")
    flock_id = fields.Many2one('farm.flock', domain="[('farm_id', '=', farm_id), ('state', '=', 'active')]")
    cycle_id = fields.Many2one('farm.crop.cycle', string='Crop Cycle',
                               domain="[('farm_id', '=', farm_id)]")
    product_id = fields.Many2one('product.product', string='Product')
    name = fields.Char('Description')
    qty = fields.Float('Quantity', default=1.0, required=True)
    price_unit = fields.Monetary('Unit Price')
    tax_ids = fields.Many2many('account.tax', string='Taxes',
                               domain="[('type_tax_use', '=', 'sale')]")
    subtotal = fields.Monetary(compute='_compute_subtotal', store=True)

    @api.depends('qty', 'price_unit')
    def _compute_subtotal(self):
        for line in self:
            line.subtotal = line.qty * line.price_unit

    @api.constrains('qty')
    def _check_qty(self):
        for line in self:
            if line.qty <= 0:
                raise ValidationError(_("Quantity must be positive."))
            if line.sale_type == 'animal' and line.qty != 1:
                raise ValidationError(_("Livestock lines must have a quantity of 1 (one line per animal)."))

    @api.onchange('animal_id')
    def _onchange_animal_id(self):
        if self.animal_id:
            self.name = _("Livestock: %(tag)s (%(species)s)",
                          tag=self.animal_id.display_name, species=self.animal_id.species_id.name)
            self.qty = 1

    @api.onchange('flock_id')
    def _onchange_flock_id(self):
        if self.flock_id:
            self.name = _("%(species)s - flock %(flock)s",
                          species=self.flock_id.species_id.name, flock=self.flock_id.name)

    @api.onchange('cycle_id')
    def _onchange_cycle_id(self):
        if self.cycle_id:
            crop_product = self.cycle_id.crop_id.product_id
            if crop_product and not self.product_id:
                self.product_id = crop_product
                self.price_unit = crop_product.list_price
            self.name = _("%(crop)s - %(cycle)s", crop=self.cycle_id.crop_id.name, cycle=self.cycle_id.name)

    @api.onchange('product_id')
    def _onchange_product_id(self):
        if self.product_id:
            self.name = self.product_id.display_name
            self.price_unit = self.product_id.list_price
            self.tax_ids = self.product_id.taxes_id.filtered(
                lambda t: t.company_id == self.sale_id.company_id) if self.sale_id.company_id \
                else self.product_id.taxes_id

    def _check_sellable(self):
        for line in self:
            if line.sale_type == 'animal':
                animal = line.animal_id
                if not animal:
                    raise UserError(_("Select an animal on every livestock line."))
                if animal.state != 'active':
                    raise UserError(_("%s is not active and cannot be sold.", animal.display_name))
                if animal.in_withdrawal:
                    raise UserError(_("%s is within a medication withdrawal period.", animal.display_name))
            elif line.sale_type == 'bird':
                if not line.flock_id:
                    raise UserError(_("Select a flock on every bird line."))
                if line.flock_id.in_withdrawal:
                    raise UserError(_("Flock %s is within a medication withdrawal period.", line.flock_id.name))
                if line.qty != int(line.qty):
                    raise UserError(_("Bird quantities must be whole numbers."))
            elif line.sale_type in ('egg', 'crop') and not line.product_id:
                raise UserError(_("Select a product on egg and crop lines."))

    def _deliver(self):
        for line in self:
            sale = line.sale_id
            if line.sale_type == 'animal':
                line.animal_id.write({
                    'state': 'sold', 'exit_date': sale.date,
                    'exit_reason': _('Sold (%s)', sale.name)})
            elif line.product_id and line.product_id.is_storable:
                farm = sale.farm_id
                farm._do_stock_move(
                    line.product_id.with_company(farm.company_id), line.qty,
                    farm._get_store_location(), self.env.ref('stock.stock_location_customers'),
                    sale.name)
