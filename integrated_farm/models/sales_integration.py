from odoo import api, fields, models, _
from odoo.exceptions import ValidationError

SOURCE_FIELDS = ('farm_flock_id', 'farm_animal_id', 'farm_cycle_id')

def check_sources(line):
    sources = [line[f] for f in SOURCE_FIELDS if line[f]]
    if len(sources) > 1:
        raise ValidationError(_('Select only one farm production source per line.'))
    if sources and sources[0].company_id != line.company_id:
        raise ValidationError(_('Farm production source must belong to the transaction company.'))

class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'
    farm_flock_id = fields.Many2one('farm.flock', string='Flock', ondelete="restrict", domain="[('company_id', '=', company_id)]")
    farm_animal_id = fields.Many2one('farm.animal', string='Animal', ondelete="restrict", domain="[('company_id', '=', company_id)]")
    farm_cycle_id = fields.Many2one('farm.crop.cycle', string='Crop Cycle', ondelete="restrict", domain="[('company_id', '=', company_id)]")
    @api.constrains(*SOURCE_FIELDS, 'company_id')
    def _check_farm_sources(self):
        for line in self:
            check_sources(line)

    def _prepare_invoice_line(self, **optional_values):
        vals = super()._prepare_invoice_line(**optional_values)
        vals.update({f: self[f].id for f in SOURCE_FIELDS})
        return vals

class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'
    farm_flock_id = fields.Many2one('farm.flock', string='Flock', ondelete="restrict", domain="[('company_id', '=', company_id)]")
    farm_animal_id = fields.Many2one('farm.animal', string='Animal', ondelete="restrict", domain="[('company_id', '=', company_id)]")
    farm_cycle_id = fields.Many2one('farm.crop.cycle', string='Crop Cycle', ondelete="restrict", domain="[('company_id', '=', company_id)]")
    farm_legacy_sale_line_id = fields.Many2one('farm.sale.line', readonly=True, copy=False, ondelete='set null')

    @api.constrains(*SOURCE_FIELDS, 'company_id')
    def _check_farm_sources(self):
        for line in self:
            check_sources(line)

    @api.constrains('sale_line_ids', *SOURCE_FIELDS)
    def _check_farm_sale_consistency(self):
        for line in self:
            for sale in line.sale_line_ids:
                if any(sale[f] != line[f] for f in SOURCE_FIELDS):
                    raise ValidationError(_('Invoice and sales line farm sources must match.'))

def revenue_values(rec, field, legacy_field):
    # Respect access rights; never sudo financial records.
    if not rec.env['sale.order.line'].has_access('read'):
        raise ValidationError(_('Sales read access is required for integrated profitability.'))
    sales = rec.env['sale.order.line'].search([(field, '=', rec.id), ('order_id.state', 'in', ['sale', 'done']), ('display_type', '=', False)])
    legacy = rec.env['farm.sale.line'].search([(legacy_field, '=', rec.id), ('sale_state', 'in', ['confirmed', 'invoiced'])])
    currency = rec.company_id.currency_id
    confirmed = sum(l.currency_id._convert(l.price_subtotal, currency, rec.company_id, fields.Date.to_date(l.order_id.date_order)) for l in sales) + sum(legacy.mapped('subtotal'))
    invoices = rec.env['account.move.line'].search([(field, '=', rec.id), ('move_id.state', '=', 'posted'), ('move_id.move_type', 'in', ['out_invoice', 'out_refund']), ('display_type', '=', 'product')])
    invoiced = -sum(invoices.mapped('balance'))
    # Invoice-level residual allocation is an estimate, not line-level reconciliation.
    outstanding = 0.0
    for line in invoices:
        move = line.move_id
        ratio = abs(move.amount_residual / move.amount_total) if move.amount_total else 0.0
        outstanding += -line.balance * ratio
    return confirmed, invoiced, outstanding

class FlockRevenue(models.Model):
    _inherit = 'farm.flock'

    standard_sale_line_ids = fields.One2many('sale.order.line', 'farm_flock_id')
    farm_invoice_line_ids = fields.One2many('account.move.line', 'farm_flock_id')
    confirmed_sales = fields.Monetary(compute='_compute_integrated_revenue', groups='account.group_account_invoice')
    invoiced_revenue = fields.Monetary(compute='_compute_integrated_revenue', groups='account.group_account_invoice')
    estimated_outstanding = fields.Monetary(compute='_compute_integrated_revenue', groups='account.group_account_invoice')
    estimated_received = fields.Monetary(compute='_compute_integrated_revenue', groups='account.group_account_invoice')
    operational_profit = fields.Monetary(compute='_compute_integrated_revenue', groups='account.group_account_invoice')
    profit_margin = fields.Float(compute='_compute_integrated_revenue', groups='account.group_account_invoice')
    cost_recovery = fields.Float(compute='_compute_integrated_revenue', groups='account.group_account_invoice')

    @api.depends('total_cost', 'standard_sale_line_ids.price_subtotal', 'standard_sale_line_ids.order_id.state', 'farm_invoice_line_ids.balance', 'farm_invoice_line_ids.move_id.state', 'farm_invoice_line_ids.move_id.amount_residual')
    def _compute_integrated_revenue(self):
        for rec in self:
            confirmed, invoiced, outstanding = revenue_values(rec, 'farm_flock_id', 'flock_id')
            rec.confirmed_sales = confirmed
            rec.invoiced_revenue = invoiced
            rec.estimated_outstanding = outstanding
            rec.estimated_received = invoiced - outstanding
            rec.operational_profit = invoiced - rec.total_cost
            rec.profit_margin = 100 * rec.operational_profit / invoiced if invoiced else 0
            rec.cost_recovery = 100 * invoiced / rec.total_cost if rec.total_cost else 0

    def action_farm_revenue_invoices(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Farm Invoices'), 'res_model': 'account.move', 'view_mode': 'list,form', 'domain': [('invoice_line_ids.farm_flock_id', '=', self.id), ('move_type', 'in', ['out_invoice','out_refund'])]}

    def action_farm_revenue_sales(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Farm Sales Orders'), 'res_model': 'sale.order', 'view_mode': 'list,form', 'domain': [('order_line.farm_flock_id', '=', self.id)]}

class AnimalRevenue(models.Model):
    _inherit = 'farm.animal'

    standard_sale_line_ids = fields.One2many('sale.order.line', 'farm_animal_id')
    farm_invoice_line_ids = fields.One2many('account.move.line', 'farm_animal_id')
    confirmed_sales = fields.Monetary(compute='_compute_integrated_revenue', groups='account.group_account_invoice')
    invoiced_revenue = fields.Monetary(compute='_compute_integrated_revenue', groups='account.group_account_invoice')
    estimated_outstanding = fields.Monetary(compute='_compute_integrated_revenue', groups='account.group_account_invoice')
    estimated_received = fields.Monetary(compute='_compute_integrated_revenue', groups='account.group_account_invoice')
    operational_profit = fields.Monetary(compute='_compute_integrated_revenue', groups='account.group_account_invoice')
    profit_margin = fields.Float(compute='_compute_integrated_revenue', groups='account.group_account_invoice')
    cost_recovery = fields.Float(compute='_compute_integrated_revenue', groups='account.group_account_invoice')
    total_cost = fields.Monetary(compute='_compute_animal_cost')
    feed_log_ids = fields.One2many('farm.feed.log', 'animal_id')
    animal_expense_ids = fields.One2many('farm.expense', 'animal_id')

    @api.depends('purchase_cost', 'feed_log_ids.cost', 'feed_log_ids.state', 'health_ids.cost', 'health_ids.state', 'animal_expense_ids.amount', 'animal_expense_ids.state')
    def _compute_animal_cost(self):
        for rec in self:
            rec.total_cost = rec.purchase_cost + sum(rec.feed_log_ids.filtered(lambda l: l.state == 'done').mapped('cost')) + sum(rec.health_ids.filtered(lambda l: l.state == 'done').mapped('cost')) + sum(rec.animal_expense_ids.filtered(lambda l: l.state in ('confirmed','billed')).mapped('amount'))

    @api.depends('total_cost', 'standard_sale_line_ids.price_subtotal', 'standard_sale_line_ids.order_id.state', 'farm_invoice_line_ids.balance', 'farm_invoice_line_ids.move_id.state', 'farm_invoice_line_ids.move_id.amount_residual')
    def _compute_integrated_revenue(self):
        for rec in self:
            confirmed, invoiced, outstanding = revenue_values(rec, 'farm_animal_id', 'animal_id')
            rec.confirmed_sales = confirmed
            rec.invoiced_revenue = invoiced
            rec.estimated_outstanding = outstanding
            rec.estimated_received = invoiced - outstanding
            rec.operational_profit = invoiced - rec.total_cost
            rec.profit_margin = 100 * rec.operational_profit / invoiced if invoiced else 0
            rec.cost_recovery = 100 * invoiced / rec.total_cost if rec.total_cost else 0

    def action_farm_revenue_invoices(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Farm Invoices'), 'res_model': 'account.move', 'view_mode': 'list,form', 'domain': [('invoice_line_ids.farm_animal_id', '=', self.id), ('move_type', 'in', ['out_invoice','out_refund'])]}

    def action_farm_revenue_sales(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Farm Sales Orders'), 'res_model': 'sale.order', 'view_mode': 'list,form', 'domain': [('order_line.farm_animal_id', '=', self.id)]}

class CropRevenue(models.Model):
    _inherit = 'farm.crop.cycle'

    standard_sale_line_ids = fields.One2many('sale.order.line', 'farm_cycle_id')
    farm_invoice_line_ids = fields.One2many('account.move.line', 'farm_cycle_id')
    confirmed_sales = fields.Monetary(compute='_compute_integrated_revenue', groups='account.group_account_invoice')
    invoiced_revenue = fields.Monetary(compute='_compute_integrated_revenue', groups='account.group_account_invoice')
    estimated_outstanding = fields.Monetary(compute='_compute_integrated_revenue', groups='account.group_account_invoice')
    estimated_received = fields.Monetary(compute='_compute_integrated_revenue', groups='account.group_account_invoice')
    operational_profit = fields.Monetary(compute='_compute_integrated_revenue', groups='account.group_account_invoice')
    profit_margin = fields.Float(compute='_compute_integrated_revenue', groups='account.group_account_invoice')
    cost_recovery = fields.Float(compute='_compute_integrated_revenue', groups='account.group_account_invoice')

    @api.depends('total_cost', 'standard_sale_line_ids.price_subtotal', 'standard_sale_line_ids.order_id.state', 'farm_invoice_line_ids.balance', 'farm_invoice_line_ids.move_id.state', 'farm_invoice_line_ids.move_id.amount_residual')
    def _compute_integrated_revenue(self):
        for rec in self:
            confirmed, invoiced, outstanding = revenue_values(rec, 'farm_cycle_id', 'cycle_id')
            rec.confirmed_sales = confirmed
            rec.invoiced_revenue = invoiced
            rec.estimated_outstanding = outstanding
            rec.estimated_received = invoiced - outstanding
            rec.operational_profit = invoiced - rec.total_cost
            rec.profit_margin = 100 * rec.operational_profit / invoiced if invoiced else 0
            rec.cost_recovery = 100 * invoiced / rec.total_cost if rec.total_cost else 0

    def action_farm_revenue_invoices(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Farm Invoices'), 'res_model': 'account.move', 'view_mode': 'list,form', 'domain': [('invoice_line_ids.farm_cycle_id', '=', self.id), ('move_type', 'in', ['out_invoice','out_refund'])]}

    def action_farm_revenue_sales(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Farm Sales Orders'), 'res_model': 'sale.order', 'view_mode': 'list,form', 'domain': [('order_line.farm_cycle_id', '=', self.id)]}

