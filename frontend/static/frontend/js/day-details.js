import { apiFetch } from './session.js';

const dayId = window.location.pathname.split('/').filter(Boolean).at(-1);
const money = new Intl.NumberFormat('en-KE', { style: 'currency', currency: 'KES', maximumFractionDigits: 2 });
const number = new Intl.NumberFormat('en-KE', { maximumFractionDigits: 2 });
let saleVolumeChart;

const esc = (value) => String(value ?? '').replace(/[&<>'"]/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[char]));
const row = (title, detail, meta = '') => `<div class="ledger-row"><strong>${esc(title)}</strong><p>${detail}</p>${meta ? `<p class="muted">${esc(meta)}</p>` : ''}</div>`;
const empty = (message) => `<p class="muted">${message}</p>`;

document.addEventListener('DOMContentLoaded', async () => {
    bindStatementPlaceholder();
    try {
        const response = await apiFetch(`/api/days/${encodeURIComponent(dayId)}/`);
        if (!response.ok) throw new Error('The requested business day was not found.');
        render(await response.json());
    } catch (error) {
        document.getElementById('dayTitle').textContent = error.message;
    }
});

function render(day) {
    dayTitle.textContent = new Date(`${day.date}T12:00:00`).toLocaleDateString('en-KE', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
    dayState.textContent = day.is_closed ? 'Day closed' : 'Day currently open';
    openingBalance.textContent = `${number.format(day.opening_balance)} Kg`;
    closingBalance.textContent = `${number.format(day.closing_balance)} Kg`;
    totalWeightSold.textContent = `${number.format(day.total_weight_sold || 0)} kg`;
    fishSales.textContent = money.format(day.analytics.fish_sales);
    fryingRevenue.textContent = money.format(day.analytics.frying_revenue);
    netProfit.textContent = money.format(day.analytics.net_profit_loss);
    netProfit.parentElement.classList.toggle('negative', day.analytics.net_profit_loss < 0);

    invoices.innerHTML = day.invoices.length ? `<div class="ledger-list">${day.invoices.map((invoice) => row(
        `${invoice.supplier} · ${money.format(invoice.total_cost)}`,
        `Claimed ${number.format(invoice.weight)} kg · physically received ${number.format(invoice.received_weight)} kg · loss ${number.format(invoice.weight_loss)} kg<br>${invoice.received_items.map((item) => `${esc(item.fish_size__name)}: ${number.format(item.weight_received)} kg received`).join('<br>') || 'No physical receipt recorded'}`,
        `Recorded by ${invoice.recorded_by} · paid ${money.format(invoice.amount_paid)}`
    )).join('')}</div>` : empty('No supply invoices were recorded.');
    sales.innerHTML = day.sales.length ? `<div class="ledger-list">${day.sales.map((sale) => row(
        `${sale.customer} · ${money.format(sale.total_amount)}`,
        sale.items.map((item) => `${esc(item.fish_size)}: ${number.format(item.weight)} kg × ${money.format(item.rate)}${item.frying_fee > 0 ? ` + frying ${money.format(item.frying_fee)}` : ''}`).join('<br>'),
        `Cashier: ${sale.cashier} · paid ${money.format(sale.amount_paid)}`
    )).join('')}</div>` : empty('No fish sales were recorded.');
    expenses.innerHTML = day.expenses.length ? `<div class="ledger-list">${day.expenses.map((expense) => row(expense.item_name, money.format(expense.amount), `Recorded by ${expense.recorded_by}`)).join('')}</div>` : empty('No expenses were recorded.');
    spoilages.innerHTML = day.spoilages.length ? `<div class="ledger-list">${day.spoilages.map((spoilage) => row(spoilage.fish_size, `${number.format(spoilage.weight)} kg · ${spoilage.quantity} pieces · estimated loss ${money.format(spoilage.value)}`, `Recorded by ${spoilage.recorded_by}`)).join('')}</div>` : empty('No spoilages were recorded.');
    stockReconciliations.innerHTML = day.stock_reconciliations.length ? `<div class="ledger-list">${day.stock_reconciliations.map((count) => row(count.fish_size, `System ${number.format(count.system_weight)} kg · physical ${number.format(count.physical_weight)} kg · variance ${number.format(count.variance_weight)} kg`, `Recorded by ${count.recorded_by}`)).join('')}</div>` : empty('No physical stock updates were recorded.');
    outsideFryings.innerHTML = day.outside_fryings.length ? `<div class="ledger-list">${day.outside_fryings.map((frying) => row(frying.source, `${frying.quantity} pieces · ${money.format(frying.total_fee)}`)).join('')}</div>` : empty('No outside-shop frying was recorded.');
    balancePayments.innerHTML = day.balance_payments.length ? `<div class="ledger-list">${day.balance_payments.map((payment) => row(payment.customer, `${money.format(payment.amount)} paid · remaining balance ${money.format(payment.remaining_balance)}`, `Recorded by ${payment.recorded_by}`)).join('')}</div>` : empty('No balance payments were recorded.');
    renderSaleVolume(day.sales);
}

function renderSaleVolume(sales) {
    const volumes = new Map();
    sales.flatMap((sale) => sale.items).forEach((item) => volumes.set(item.fish_size, (volumes.get(item.fish_size) || 0) + Number(item.weight)));
    saleVolumeChart?.destroy();
    saleVolumeChart = new Chart(document.getElementById('saleVolumeChart'), {
        type: 'bar', data: { labels: [...volumes.keys()], datasets: [{ label: 'Weight sold (kg)', data: [...volumes.values()], backgroundColor: '#058b76', borderRadius: 6 }] },
        options: { responsive: true, maintainAspectRatio: false, scales: { y: { beginAtZero: true, ticks: { callback: (value) => `${number.format(value)} kg` } } } },
    });
}

function bindStatementPlaceholder() {
    openDayStatement.onclick = () => { dayStatementModal.hidden = false; dayStatementStatus.textContent = ''; };
    closeDayStatement.onclick = () => { dayStatementModal.hidden = true; };
    dayStatementForm.addEventListener('submit', async (event) => {
        event.preventDefault();
        const form = event.currentTarget;
        const submitButton = form.querySelector('[type="submit"]');
        const email = form.email.value.trim();
        const password = form.password.value;
        if (!email || !password) {
            dayStatementStatus.textContent = 'Enter both the destination email and your password.';
            return;
        }

        submitButton.disabled = true;
        dayStatementStatus.textContent = 'Authenticating and queuing the statement…';
        try {
            const response = await apiFetch(`/api/days/${encodeURIComponent(dayId)}/send-full-day-statement/`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ email, password }),
            });
            const payload = await response.json().catch(() => ({}));
            if (!response.ok) {
                const error = payload.email || payload.password || payload.detail || 'Unable to send the statement.';
                throw new Error(Array.isArray(error) ? error.join(' ') : error);
            }
            form.password.value = '';
            dayStatementStatus.textContent = payload.detail || 'Statement queued for email delivery.';
        } catch (error) {
            dayStatementStatus.textContent = error.message;
        } finally {
            submitButton.disabled = false;
        }
    });
}
