from datetime import timedelta
from odoo import api, fields, models, _
from odoo.exceptions import AccessError


class FarmDashboard(models.Model):
    _inherit = 'farm.farm'

    @api.model
    def dashboard_data(self, farm_id=False):
        if not self.env.user.has_group('integrated_farm.group_farm_user'):
            raise AccessError(_('Farm access required.'))
        farms = self.search([('company_id', 'in', self.env.companies.ids)])
        result = {'farms': [{'id': f.id, 'name': f.name, 'company': f.company_id.name} for f in farms], 'tiles': [], 'charts': [], 'farm_id': False}
        if not farms:
            return result
        farm = farms.filtered(lambda f: f.id == farm_id) if farm_id else farms[:1]
        if not farm:
            raise AccessError(_('Farm unavailable.'))
        today = fields.Date.context_today(farm)
        start = today.replace(day=1)
        soon = today + timedelta(days=7)
        base = [('farm_id', '=', farm.id)]
        active = [('state', '=', 'active')]
        month = [('date', '>=', start), ('date', '<=', today)]
        eggs = [('state', '=', 'confirmed')]
        expenses = [('state', 'in', ['confirmed', 'billed'])]
        sales = [('sale_state', 'in', ['confirmed', 'invoiced'])]
        sale_headers = [('state', 'in', ['confirmed', 'invoiced'])]
        growing = [('state', '=', 'growing')]
        pending = [('state', '=', 'planned'), ('date', '<=', soon)]
        currency = farm.currency_id.name
        result.update(farm_id=farm.id, name=farm.name, currency=currency, date=str(today))

        def count(model, domain):
            return self.env[model].search_count(base + domain)

        def total(model, field, domain):
            return self.env[model]._read_group(base + domain, [], [field + ':sum'])[0][0] or 0

        def tile(label, model, domain, icon, tone, field=None, unit='', action_model=None, action_domain=None):
            value = total(model, field, domain) if field else count(model, domain)
            result['tiles'].append(dict(label=label, value=value, unit=unit, icon=icon, tone=tone,
                model=action_model or model, domain=base + (action_domain if action_domain is not None else domain)))

        tile('Livestock', 'farm.animal', active, 'fa-paw', 'green')
        tile('Active flocks', 'farm.flock', active, 'fa-th-large', 'blue')
        tile('Live birds', 'farm.flock', active, 'fa-leaf', 'teal', 'current_qty')
        tile('Eggs today', 'farm.egg.production', eggs + [('date', '=', today)], 'fa-sun-o', 'amber', 'total_eggs')
        tile('Eggs this month', 'farm.egg.production', eggs + month, 'fa-calendar', 'amber', 'total_eggs')
        tile('Pregnancies', 'farm.breeding', [('state', '=', 'pregnant')], 'fa-heart', 'purple')
        tile('Incubating batches', 'farm.hatchery.batch', [('state', '=', 'incubating')], 'fa-clock-o', 'blue')
        tile('Health tasks due', 'farm.health.event', pending, 'fa-medkit', 'red')
        tile('Sales MTD', 'farm.sale.line', sales + month, 'fa-line-chart', 'green', 'subtotal', currency, 'farm.sale', sale_headers + month)
        tile('Expenses MTD', 'farm.expense', expenses + month, 'fa-money', 'red', 'amount', currency)
        tile('Fields and plots', 'farm.field', [], 'fa-map', 'teal')
        tile('Growing crop cycles', 'farm.crop.cycle', growing, 'fa-leaf', 'green')
        tile('Planted area', 'farm.crop.cycle', growing, 'fa-map-o', 'teal', 'area', 'ha')
        tile('Harvest records MTD', 'farm.crop.harvest', [('state', '=', 'confirmed')] + month, 'fa-truck', 'amber')
        tile('Crop tasks due', 'farm.crop.operation', pending, 'fa-tasks', 'purple')
        # Harvest quantities must not combine unlike units of measure.
        harvests = self.env['farm.crop.harvest'].search(base + month + [('state', '=', 'confirmed')])
        units = {}
        for h in harvests:
            key = h.uom_id.name or _('Unspecified unit')
            units[key] = units.get(key, 0) + h.qty_net
        for unit, value in sorted(units.items()):
            result['tiles'].append(dict(label='Net harvest MTD', value=value, unit=unit, icon='fa-truck', tone='amber', model='farm.crop.harvest', domain=base + month + [('state', '=', 'confirmed'), ('uom_id.name', '=', unit)]))

        def chart(title, kind, labels, series, unit=''):
            result['charts'].append(dict(title=title, kind=kind, labels=labels, series=series, unit=unit))

        def grouped(model, field, domain, measure=None):
            rows = self.env[model]._read_group(base + domain, [field], [measure + ':sum' if measure else '__count'])
            return [(r.display_name if r else _('Unspecified'), v or 0) for r, v in rows]

        for title, model, field, domain, measure, kind in [
            ('Livestock by species', 'farm.animal', 'species_id', active, None, 'donut'),
            ('Live birds by species', 'farm.flock', 'species_id', active, 'current_qty', 'donut'),
            ('Growing area by crop', 'farm.crop.cycle', 'crop_id', growing, 'area', 'bar'),
            ('Expenses by category • MTD', 'farm.expense', 'category_id', expenses + month, 'amount', 'bar'),
        ]:
            rows = grouped(model, field, domain, measure)
            chart(title, kind, [r[0] for r in rows], [{'name': title, 'values': [r[1] for r in rows]}], currency if model == 'farm.expense' else ('ha' if measure == 'area' else ''))
        days = [today - timedelta(days=i) for i in range(29, -1, -1)]
        rows = self.env['farm.egg.production']._read_group(base + eggs + [('date', '>=', days[0]), ('date', '<=', today)], ['date:day'], ['total_eggs:sum'])
        daily = {fields.Date.to_date(d): v or 0 for d, v in rows}
        chart('Egg production • last 30 days', 'line', [d.strftime('%d %b') for d in days], [{'name': 'Eggs', 'values': [daily.get(d, 0) for d in days]}])
        months = [start]
        for i in range(5):
            months.insert(0, (months[0] - timedelta(days=1)).replace(day=1))
        series = []
        for label, model, field, domain in [('Sales', 'farm.sale.line', 'subtotal', sales), ('Expenses', 'farm.expense', 'amount', expenses)]:
            rows = self.env[model]._read_group(base + domain + [('date', '>=', months[0]), ('date', '<=', today)], ['date:month'], [field + ':sum'])
            values = {fields.Date.to_date(d): v or 0 for d, v in rows}
            series.append({'name': label, 'values': [values.get(m, 0) for m in months]})
        chart('Sales vs expenses • six months', 'bar', [m.strftime('%b %Y') for m in months], series, currency)
        for model, title in [('farm.health.event', 'Health tasks'), ('farm.crop.operation', 'Crop tasks')]:
            chart(title + ' • due within 7 days', 'donut', ['Overdue', 'Today through next 7 days'], [{'name': title, 'values': [count(model, [('state', '=', 'planned'), ('date', '<', today)]), count(model, [('state', '=', 'planned'), ('date', '>=', today), ('date', '<=', soon)])]}])
        for item in result['tiles']:
            item['domain'] = [(field, op, fields.Date.to_string(value) if isinstance(value, type(today)) else value)
                              for field, op, value in item['domain']]
        return result
