/** @odoo-module **/
import { Component, onWillStart, useState } from '@odoo/owl';
import { registry } from '@web/core/registry';
import { useService } from '@web/core/utils/hooks';

class FarmDashboard extends Component {
    static template = 'integrated_farm.AdvancedDashboard';
    setup() {
        this.orm = useService('orm');
        this.action = useService('action');
        this.state = useState({data: {farms: [], tiles: [], charts: []}, busy: false, error: ''});
        this.colors = ['#15976e','#3985d5','#e5a12b','#9465ce','#e16b78','#16a9ad','#67778d','#b4a04e'];
        onWillStart(() => this.load());
    }
    async load(id = false) {
        if (this.state.busy) return;
        this.state.busy = true;
        this.state.error = '';
        try { this.state.data = await this.orm.call('farm.farm', 'dashboard_data', [id]); }
        catch (e) { this.state.error = e.data?.message || e.message || 'Unable to load dashboard'; }
        finally { this.state.busy = false; }
    }
    selectFarm(ev) { this.load(Number(ev.target.value)); }
    refresh() { this.load(this.state.data.farm_id); }
    classic() { this.action.doAction('integrated_farm.action_farm_farm'); }
    openTile(tile) { this.action.doAction({type:'ir.actions.act_window', name:tile.label, res_model:tile.model, views:[[false,'list'],[false,'form']], domain:tile.domain, context:{default_farm_id:this.state.data.farm_id}, target:'current'}); }
    fmt(v) { return new Intl.NumberFormat(undefined,{maximumFractionDigits:2}).format(v || 0); }
    color(i) { return this.colors[i % this.colors.length]; }
    hasData(c) { return c.series.some(s => s.values.some(v => v !== 0)); }
    bounds(c) { const values = c.series.flatMap(s => s.values); return [Math.min(0,...values), Math.max(0,...values) || 1]; }
    y(c,v) { const [lo,hi] = this.bounds(c); return 170 - (v-lo)/(hi-lo)*145; }
    x(c,i) { return 45 + (i+0.5)* 330/Math.max(1,c.labels.length); }
    barWidth(c) { return Math.min(35, 260/Math.max(1,c.labels.length)/c.series.length); }
    barX(c,i,j) { return this.x(c,i)+(j-c.series.length/2)*this.barWidth(c); }
    line(c,s) { return s.values.map((v,i)=>`${this.x(c,i)},${this.y(c,v)}`).join(' '); }
    ticks(c) { const [lo,hi] = this.bounds(c); return [lo,lo+(hi-lo)/2,hi]; }
    showLabel(c,i) { return c.labels.length <= 6 || i % Math.ceil(c.labels.length/5) === 0 || i === c.labels.length-1; }
    barTop(c,v) { return Math.min(this.y(c,v),this.y(c,0)); }
    barHeight(c,v) { return Math.abs(this.y(c,v)-this.y(c,0)); }
    shortLabel(s) { return s.length > 12 ? s.slice(0,11)+'…' : s; }
    donut(c) { let offset=0; const total=c.series[0].values.reduce((a,b)=>a+Math.max(0,b),0); return c.series[0].values.map((v,i)=>{const length=total?Math.max(0,v)/total*100:0;const item={length,offset:-offset,color:this.color(i)};offset+=length;return item;}); }
    donutTotal(c) { return c.series[0].values.reduce((a,b)=>a+b,0); }
}
registry.category('actions').add('integrated_farm.dashboard', FarmDashboard);
