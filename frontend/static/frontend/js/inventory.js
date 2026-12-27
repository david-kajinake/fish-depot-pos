import { apiFetch } from './session.js';
import { collectReceivedItems, collectSupplyItems, supplyTotals } from './utils/inventory-utils.js';
import { queueStatement, statementPayload, waitForStatement } from './utils/statementTasks.js';

/* --- INVENTORY MODULE LOGIC --- */

let analyticsChart = null;
let allInvoicesData = [];
let fishSizesData = [];

// Global calculation function invoked by inline row input events
window.calculateRow = function(inputElement) {
    const row = inputElement.closest('tr');
    const weight = parseFloat(row.querySelector('.row-weight').value) || 0;
    const rate = parseFloat(row.querySelector('.row-rate').value) || 0;
    
    const amount = weight * rate;
    row.querySelector('.row-amount').innerText = amount.toFixed(2);
    
    window.updateGrandTotals();
};

// Calculate modal dynamic totals
window.updateGrandTotals = function() {
    const totals = supplyTotals(document.querySelectorAll('#supplyRowContainer tr'));
    const extraCharges = Number(document.getElementById('extraCharges')?.value) || 0;
    const totalInvoiceCost = totals.amount + extraCharges;

    document.getElementById('totalQty').innerText = totals.quantity;
    document.getElementById('totalWeight').innerText = totals.weight.toFixed(2);
    document.getElementById('totalAmount').innerText = totals.amount.toLocaleString(undefined, {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2
    });
    document.getElementById('fishInvoiceAmount').innerText = totals.amount.toFixed(2);
    document.getElementById('extraChargesDisplay').innerText = extraCharges.toFixed(2);
    document.getElementById('totalInvoiceCostDisplay').innerText = totalInvoiceCost.toFixed(2);
    window.updateStockReceiptComparison();
};

window.calculateReceivedRow = function(inputElement) {
    const row = inputElement.closest('tr');
    const weight = Number(row.querySelector('.received-weight').value) || 0;
    const rate = Number(row.querySelector('.received-rate').value) || 0;
    row.querySelector('.received-amount').innerText = (weight * rate).toFixed(2);
    window.updateReceivedTotals();
};

window.updateReceivedTotals = function() {
    const rows = [...document.querySelectorAll('#receivedRowContainer tr')];
    const totals = rows.reduce((value, row) => ({
        weight: value.weight + (Number(row.querySelector('.received-weight').value) || 0),
        amount: value.amount + (Number(row.querySelector('.received-amount').textContent) || 0),
    }), { weight: 0, amount: 0 });
    document.getElementById('receivedTotalWeight').innerText = totals.weight.toFixed(2);
    document.getElementById('receivedTotalAmount').innerText = totals.amount.toFixed(2);
    window.updateStockReceiptComparison();
};

window.updateStockReceiptComparison = function() {
    const comparison = document.getElementById('stockReceiptComparison');
    if (!comparison) return;
    const claimWeight = Number(document.getElementById('totalWeight')?.textContent.replace(/,/g, '')) || 0;
    const receivedWeight = Number(document.getElementById('receivedTotalWeight')?.textContent.replace(/,/g, '')) || 0;
    const claimAmount = Number(document.getElementById('totalAmount')?.textContent.replace(/,/g, '')) || 0;
    const measuredValue = Number(document.getElementById('receivedTotalAmount')?.textContent.replace(/,/g, '')) || 0;
    const weightDifference = claimWeight - receivedWeight;
    const valueDifference = claimAmount - measuredValue;
    comparison.innerHTML = `<strong>Claim vs physical receipt</strong><span>Weight difference: ${weightDifference.toFixed(2)} kg</span><span>Value difference: KES ${valueDifference.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span><small>The supplier payment remains the claimed invoice amount.</small>`;
};

/* --- DOM Content Loaded Initialization --- */
document.addEventListener("DOMContentLoaded", () => {
    
    // Initial Fetches using our authFetch helper
    initAnalyticsChart();
    loadLiveStock();
    fetchPastSupplyInvoices();
    loadSpoilages();

    // Modal Events
    const supplyModal = document.getElementById('supplyModal');
    document.getElementById('open-supply-modal-button').addEventListener('click', openSupplyModal);
    document.getElementById('close-supply-modal-button').addEventListener('click', closeSupplyModal);
    document.getElementById('cancel-modal-btn').addEventListener('click', closeSupplyModal);
    document.getElementById('add-supply-row-button').addEventListener('click', addSupplyRow);
    document.getElementById('add-received-row-button').addEventListener('click', addReceivedRow);
    const stockUpdateModal = document.getElementById('stockUpdateModal');
    document.getElementById('open-stock-update-button').addEventListener('click', () => {
        const select = document.getElementById('stockUpdateFishSize');
        select.innerHTML = '<option value="">Select size</option>' + fishSizesData.map((fish) => `<option value="${fish.id}">Size ${fish.name} · system ${Number(fish.current_stock_kg).toFixed(2)} kg</option>`).join('');
        stockUpdateModal.hidden = false;
        // The inventory stylesheet hides every modal overlay with display:none.
        // Removing `hidden` alone therefore leaves this modal invisible.
        stockUpdateModal.style.display = 'flex';
    });
    document.getElementById('close-stock-update-button').addEventListener('click', () => {
        stockUpdateModal.hidden = true;
        stockUpdateModal.style.display = 'none';
    });
    document.getElementById('stockUpdateForm').addEventListener('submit', async (event) => {
        event.preventDefault();
        const status = document.getElementById('stockUpdateStatus');
        const response = await apiFetch('/api/stock-reconciliations/', { method: 'POST', body: JSON.stringify({ fish_size: document.getElementById('stockUpdateFishSize').value, physical_weight: document.getElementById('stockUpdateWeight').value }) });
        if (!response.ok) { status.textContent = 'Could not save physical stock count.'; return; }
        const count = await response.json();
        status.textContent = `Saved. Variance: ${Number(count.variance_weight).toFixed(2)} kg.`;
        await loadLiveStock();
    });

    const fishSizesSection = document.getElementById('fishSizesSection');
    document.getElementById('toggleFishSizes').addEventListener('click', () => {
        fishSizesSection.hidden = !fishSizesSection.hidden;
        if (!fishSizesSection.hidden) {
            renderFishSizesManager();
            fishSizesSection.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
    });
    document.getElementById('closeFishSizes').addEventListener('click', () => fishSizesSection.hidden = true);
    document.getElementById('fishSizeForm').addEventListener('submit', saveFishSize);
    document.getElementById('cancelFishSizeEdit').addEventListener('click', resetFishSizeForm);

    const statementModal = document.getElementById('stockStatementModal');
    const statementForm = document.getElementById('stockStatementForm');
    const statementStatus = document.getElementById('stockStatementStatus');
    const closeStatementModal = () => {
        statementModal.hidden = true;
        statementModal.style.display = 'none';
        statementStatus.textContent = '';
    };
    document.getElementById('open-statement-modal-button').addEventListener('click', () => {
        statementModal.hidden = false;
        statementModal.style.display = 'flex';
        document.getElementById('statementEmail').focus();
    });
    document.getElementById('close-statement-modal-button').addEventListener('click', closeStatementModal);
    document.getElementById('cancel-statement-button').addEventListener('click', closeStatementModal);
    statementForm.addEventListener('submit', async (event) => {
        event.preventDefault();
        const submitButton = statementForm.querySelector('[type="submit"]');
        submitButton.disabled = true;
        statementStatus.textContent = 'Queuing statement…';
        try {
            const taskId = await queueStatement(
                '/api/supply-invoices/generate-stock-supply-statement/',
                statementPayload(statementForm),
            );
            await waitForStatement(taskId, (task) => {
                statementStatus.textContent = task.status || 'Generating and sending statement…';
            });
            statementStatus.textContent = 'Statement sent successfully.';
            statementForm.reset();
        } catch (error) {
            statementStatus.textContent = error.detail || error.email || error.date_range || error.message || 'Could not send statement.';
        } finally {
            submitButton.disabled = false;
        }
    });

    // Filter History Search
    document.getElementById('historySearchInput').addEventListener('input', (e) => {
        const query = e.target.value.toLowerCase();
        filterHistory(query);
    });

    // Chart Tabs
    document.querySelectorAll('.chart-tab-btn').forEach(btn => {
        btn.addEventListener('click', (e) => {
            document.querySelectorAll('.chart-tab-btn').forEach(b => b.classList.remove('active'));
            e.target.classList.add('active');
            const chartType = e.target.dataset.chart;
            updateChartData(chartType);
        });
    });

    // Form Submission
    document.getElementById('supply-form').addEventListener('submit', handleInvoiceSubmission);
    document.getElementById('extraCharges').addEventListener('input', window.updateGrandTotals);

    // Spoilage section
    document.getElementById('toggleSpoilageForm').onclick = () => document.getElementById('spoilageForm').classList.toggle('hidden');
    document.getElementById('spoilageForm').onsubmit = recordSpoilage;

    /* --- Modal Handlers --- */
    async function openSupplyModal() {
        // Ensure the foreign-key dropdown is populated before a row is made.
        if (fishSizesData.length === 0) await loadLiveStock();
        supplyModal.style.display = 'flex';
        document.getElementById('supplyRowContainer').innerHTML = '';
        document.getElementById('receivedRowContainer').innerHTML = '';
        addSupplyRow();
        addReceivedRow();
        await loadSuppliers();
    }

    function closeSupplyModal() {
        supplyModal.style.display = 'none';
        document.getElementById('supply-form').reset();
        window.updateGrandTotals();
        window.updateReceivedTotals();
    }

    async function loadSuppliers() {
        try {
            const response = await apiFetch('/api/suppliers/');
            const suppliers = await response.json();
            const select = document.getElementById('supplierSelect');
            select.innerHTML = '<option value="">Select Supplier...</option>';
            suppliers.forEach(s => {
                select.innerHTML += `<option value="${s.id}">${s.name}</option>`;
            });
        } catch (err) {
            console.error("Failed to load suppliers:", err);
        }
    }

    function addSupplyRow() {
        const container = document.getElementById('supplyRowContainer');
        const row = document.createElement('tr');
        row.innerHTML = `
            <td>
                <select class="row-size" required></select>
            </td>
            <td><input type="number" class="row-qty" value="0" min="0" oninput="calculateRow(this)"></td>
            <td><input type="number" step="0.01" class="row-weight" value="0" min="0" oninput="calculateRow(this)"></td>
            <td><input type="number" step="0.01" class="row-rate" value="0" min="0" oninput="calculateRow(this)"></td>
            <td class="row-amount">0.00</td>
            <td class="text-center"><button type="button" class="btn-remove-row" onclick="this.closest('tr').remove(); updateGrandTotals();">&times;</button></td>
        `;
        container.appendChild(row);
        populateSizeDropdown(row.querySelector('.row-size'));
    }

    function addReceivedRow() {
        const container = document.getElementById('receivedRowContainer');
        const row = document.createElement('tr');
        row.innerHTML = `
            <td><select class="received-size" required></select></td>
            <td><input type="number" step="0.01" class="received-weight" value="0" min="0" oninput="calculateReceivedRow(this)"></td>
            <td><input type="number" step="0.01" class="received-rate" value="0" min="0" oninput="calculateReceivedRow(this)"></td>
            <td class="received-amount">0.00</td>
            <td class="text-center"><button type="button" class="btn-remove-row" onclick="this.closest('tr').remove(); updateReceivedTotals();">&times;</button></td>`;
        container.appendChild(row);
        populateSizeDropdown(row.querySelector('.received-size'));
    }

    function populateSizeDropdown(selectElement) {
        // `fish_size` is a ForeignKey.  Only API-provided IDs are valid;
        // placeholder size numbers cause DRF's "Invalid pk" 400 response.
        selectElement.innerHTML = '<option value="">Select size...</option>';
        fishSizesData.forEach(s => {
            selectElement.innerHTML += `<option value="${s.id}">${s.name}</option>`;
        });
    }

    /* --- Data Fetching & UI Population --- */
    async function loadLiveStock() {
        try {
            const response = await apiFetch('/api/fish-sizes/');
            fishSizesData = await response.json();
            populateSpoilageSizeDropdown();
            renderFishSizesManager();
            
            const tbody = document.getElementById('stockTableBody');
            tbody.innerHTML = '';

            let totalWeightAcc = 0;
            let totalValueAcc = 0;
            let lowStockCount = 0;

            fishSizesData.forEach(fish => {
                const stockKg = parseFloat(fish.current_stock_kg || 0);
                const buyingPrice = parseFloat(fish.last_buying_price || fish.unit_price || 0);
                const sellingPrice = parseFloat(fish.selling_price || 0);
                const estValue = stockKg * buyingPrice;

                totalWeightAcc += stockKg;
                totalValueAcc += estValue;

                let statusBadge = `<span class="badge-stock badge-success">In Stock</span>`;
                if (stockKg <= 10) {
                    statusBadge = `<span class="badge-stock badge-danger">Critical Low</span>`;
                    lowStockCount++;
                } else if (stockKg <= 30) {
                    statusBadge = `<span class="badge-stock badge-warning">Low Stock</span>`;
                    lowStockCount++;
                }

                tbody.innerHTML += `
                    <tr>
                        <td><strong>${fish.name}</strong></td>
                        <td>${stockKg.toFixed(2)} KG</td>
                        <td>${buyingPrice.toFixed(2)}</td>
                        <td>${sellingPrice.toFixed(2)}</td>
                        <td>KES ${estValue.toLocaleString(undefined, {minimumFractionDigits: 2})}</td>
                        <td>${statusBadge}</td>
                    </tr>
                `;
            });

            // Update KPI cards
            document.getElementById('statTotalWeight').innerHTML = `${totalWeightAcc.toFixed(2)} <small>KG</small>`;
            document.getElementById('statTotalValue').innerText = `KES ${totalValueAcc.toLocaleString(undefined, {minimumFractionDigits: 2})}`;
            document.getElementById('statLowStockCount').innerText = lowStockCount;
            document.getElementById('liveStockBadge').innerText = `${fishSizesData.length} Categories Monitored`;

        } catch (err) {
            console.error("Error loading live stock:", err);
        }
    }

    function populateSpoilageSizeDropdown() {
        const select = document.getElementById('spoilageFishSize');
        select.innerHTML = '<option value="">Select size</option>';
        fishSizesData.forEach((fish) => {
            select.innerHTML += `<option value="${fish.id}">Size ${fish.name}</option>`;
        });
    }

    function renderFishSizesManager() {
        const list = document.getElementById('fishSizesList');
        document.getElementById('fishSizesCount').textContent = `${fishSizesData.length} ${fishSizesData.length === 1 ? 'size' : 'sizes'}`;
        if (!fishSizesData.length) {
            list.innerHTML = '<p class="text-center">No fish sizes have been created.</p>';
            return;
        }
        list.innerHTML = fishSizesData.map((fish) => `
            <article class="fish-size-item">
                <div><strong>Size ${escapeHtml(fish.name)}</strong><small>${Number(fish.current_stock_kg || 0).toFixed(2)} kg available</small></div>
                <div class="fish-size-item-prices"><span>Buy ${formatMoney(fish.buying_price_per_kg)}/kg</span><span>Retail ${formatMoney(fish.retail_price_per_kg)}/kg</span><span>Wholesale ${formatMoney(fish.wholesale_price_per_kg)}/kg</span><span>Fry ${formatMoney(fish.frying_fee)}</span></div>
                <div class="fish-size-item-actions"><button class="fish-size-edit" data-id="${escapeHtml(fish.id)}" type="button">Edit</button><button class="fish-size-delete" data-id="${escapeHtml(fish.id)}" type="button">Delete</button></div>
            </article>`).join('');
        list.querySelectorAll('.fish-size-edit').forEach((button) => button.addEventListener('click', () => editFishSize(button.dataset.id)));
        list.querySelectorAll('.fish-size-delete').forEach((button) => button.addEventListener('click', () => deleteFishSize(button.dataset.id)));
    }

    function editFishSize(id) {
        const fish = fishSizesData.find((entry) => entry.id === id);
        if (!fish) return;
        document.getElementById('fishSizeId').value = fish.id;
        document.getElementById('fishSizeName').value = fish.name;
        document.getElementById('fishSizeWeight').value = fish.current_stock_kg;
        document.getElementById('fishSizeBuyingPrice').value = fish.buying_price_per_kg;
        document.getElementById('fishSizeRetailPrice').value = fish.retail_price_per_kg;
        document.getElementById('fishSizeWholesalePrice').value = fish.wholesale_price_per_kg;
        document.getElementById('fishSizeFryingFee').value = fish.frying_fee;
        document.getElementById('fishSizeFormTitle').textContent = `Edit size ${fish.name}`;
        document.getElementById('saveFishSize').innerHTML = '<i class="fa-solid fa-floppy-disk"></i> Update fish size';
        document.getElementById('cancelFishSizeEdit').hidden = false;
        document.getElementById('fishSizeName').focus();
    }

    function resetFishSizeForm() {
        document.getElementById('fishSizeForm').reset();
        document.getElementById('fishSizeId').value = '';
        document.getElementById('fishSizeFormTitle').textContent = 'Add fish size';
        document.getElementById('saveFishSize').innerHTML = '<i class="fa-solid fa-floppy-disk"></i> Save fish size';
        document.getElementById('cancelFishSizeEdit').hidden = true;
    }

    async function saveFishSize(event) {
        event.preventDefault();
        const id = document.getElementById('fishSizeId').value;
        const submitButton = document.getElementById('saveFishSize');
        const payload = {
            name: document.getElementById('fishSizeName').value.trim(),
            current_stock_kg: document.getElementById('fishSizeWeight').value,
            buying_price_per_kg: document.getElementById('fishSizeBuyingPrice').value,
            retail_price_per_kg: document.getElementById('fishSizeRetailPrice').value,
            wholesale_price_per_kg: document.getElementById('fishSizeWholesalePrice').value,
            frying_fee: document.getElementById('fishSizeFryingFee').value,
        };
        if (id) delete payload.current_stock_kg;
        submitButton.disabled = true;
        try {
            const response = await apiFetch(id ? `/api/fish-sizes/${encodeURIComponent(id)}/` : '/api/fish-sizes/', { method: id ? 'PATCH' : 'POST', body: JSON.stringify(payload) });
            if (!response.ok) throw await response.json();
            resetFishSizeForm();
            await loadLiveStock();
        } catch (error) {
            alert(`Could not save fish size: ${formatApiError(error)}`);
        } finally {
            submitButton.disabled = false;
        }
    }

    async function deleteFishSize(id) {
        const fish = fishSizesData.find((entry) => entry.id === id);
        if (!fish || !window.confirm(`Delete fish size ${fish.name}? This cannot be undone.`)) return;
        try {
            const response = await apiFetch(`/api/fish-sizes/${encodeURIComponent(id)}/`, { method: 'DELETE' });
            if (!response.ok) throw await response.json();
            if (document.getElementById('fishSizeId').value === id) resetFishSizeForm();
            await loadLiveStock();
        } catch (error) {
            alert(`Could not delete fish size: ${formatApiError(error)}`);
        }
    }

    function formatMoney(value) {
        return `KES ${Number(value || 0).toLocaleString('en-KE', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    }

    function escapeHtml(value) {
        return String(value ?? '').replace(/[&<>"']/g, (character) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[character]));
    }

    function formatApiError(error) {
        if (error?.detail) return error.detail;
        return Object.entries(error || {}).map(([field, messages]) => `${field}: ${Array.isArray(messages) ? messages.join(', ') : messages}`).join('; ') || 'Please review the entered values.';
    }

    async function loadSpoilages() {
        try {
            const response = await apiFetch('/api/spoilages/');
            if (!response.ok) throw new Error('Could not load spoilages.');
            renderSpoilages(await response.json());
        } catch (error) {
            console.error(error);
            document.getElementById('spoilageGroups').innerHTML = '<p class="text-center">Could not load spoilages.</p>';
        }
    }

    async function fetchPastSupplyInvoices() {
        try {
            const response = await apiFetch('/api/supply-invoices/');
            allInvoicesData = await response.json();
            
            document.getElementById('statTotalInvoices').innerText = allInvoicesData.length;
            renderPastSupplies(allInvoicesData);
            updateChartData('day'); // Load initial chart
        } catch (err) {
            console.error("Error fetching supply invoices:", err);
            document.getElementById('past-supply-body').innerHTML = `<p class="text-center">Failed to load supply history.</p>`;
        }
    }

    function renderPastSupplies(invoices) {
        const container = document.getElementById('past-supply-body');
        container.innerHTML = '';

        if (invoices.length === 0) {
            container.innerHTML = `<p class="text-center" style="color: var(--text-muted);">No supply invoices recorded yet.</p>`;
            return;
        }

        invoices.forEach(supply => {
            const dateFormatted = new Date(supply.timestamp || Date.now()).toLocaleDateString('en-US', {
                year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'
            });

            const card = document.createElement('div');
            card.className = 'supply-invoice-card';

            let itemsHtml = '';
            if (supply.stock_items && supply.stock_items.length > 0) {
                supply.stock_items.forEach(item => {
                    itemsHtml += `
                        <tr>
                            <td>${item.fish_size_name || item.fish_size}</td>
                            <td>${item.quantity || 0} Pcs</td>
                            <td>${parseFloat(item.weight || 0).toFixed(2)} KG</td>
                            <td>KES ${parseFloat(item.rate || 0).toFixed(2)}</td>
                            <td>KES ${parseFloat(item.total_cost || item.amount || 0).toFixed(2)}</td>
                        </tr>
                    `;
                });
            }

            card.innerHTML = `
                <div class="invoice-summary-bar">
                    <div class="invoice-meta">
                        <div>
                            <strong>${supply.supplier_name || 'Vendor'}</strong>
                            <div style="font-size: 0.8rem; color: var(--text-muted);">${dateFormatted}</div>
                        </div>
                        <div>
                            <span style="font-size: 0.8rem; color: var(--text-muted);">REF:</span> 
                            <strong>${supply.invoice_ref || supply.id}</strong>
                        </div>
                    </div>
                    <div class="invoice-meta">
                        <div>
                            <span style="font-size: 0.8rem; color: var(--text-muted);">Claimed / received:</span>
                            <strong>${parseFloat(supply.total_weight || 0).toFixed(2)} / ${parseFloat(supply.received_total_weight || 0).toFixed(2)} KG</strong>
                            <small class="stock-loss-note">Loss: ${parseFloat(supply.weight_loss || 0).toFixed(2)} KG</small>
                        </div>
                        <div>
                            <span style="font-size: 0.8rem; color: var(--text-muted);">Invoice / measured value:</span>
                            <strong style="color: var(--ocean-blue);">KES ${parseFloat(supply.total_invoice_cost || 0).toLocaleString(undefined, {minimumFractionDigits: 2})} / KES ${parseFloat(supply.received_total_value || 0).toLocaleString(undefined, {minimumFractionDigits: 2})}</strong>
                            <small class="stock-loss-note">Fish: KES ${parseFloat(supply.invoice_amount || 0).toLocaleString(undefined, {minimumFractionDigits: 2})} · Extra charges: KES ${parseFloat(supply.extra_fees || 0).toLocaleString(undefined, {minimumFractionDigits: 2})}</small>
                            <small class="stock-loss-note">Value difference: KES ${parseFloat(supply.stock_value_difference || 0).toLocaleString(undefined, {minimumFractionDigits: 2})}</small>
                        </div>
                        <i class="fa-solid fa-chevron-down invoice-details-toggle"></i>
                    </div>
                </div>
                <div class="invoice-items-table">
                    <table>
                        <thead>
                            <tr>
                                <th>Fish Size</th>
                                <th>Quantity</th>
                                <th>Weight</th>
                                <th>Rate/KG</th>
                                <th>Subtotal</th>
                            </tr>
                        </thead>
                        <tbody>
                            ${itemsHtml}
                        </tbody>
                    </table>
                </div>
            `;

            // Toggle Expand/Collapse
            card.querySelector('.invoice-summary-bar').addEventListener('click', () => {
                card.classList.toggle('open');
            });

            container.appendChild(card);
        });
    }

    function filterHistory(query) {
        const filtered = allInvoicesData.filter(inv => {
            const supplier = (inv.supplier_name || '').toLowerCase();
            const ref = (inv.invoice_ref || inv.id || '').toString().toLowerCase();
            return supplier.includes(query) || ref.includes(query);
        });
        renderPastSupplies(filtered);
    }

    /* --- Form Submission (Using JWT authFetch) --- */
    async function handleInvoiceSubmission(e) {
        e.preventDefault();

        const invoiceData = {
            supplier: document.getElementById("supplierSelect").value,
            extra_fees: Number(document.getElementById('extraCharges').value) || 0,
            stock_items: []
        };

        invoiceData.stock_items = collectSupplyItems(document.querySelectorAll("#supplyRowContainer tr"));
        invoiceData.received_items = collectReceivedItems(document.querySelectorAll("#receivedRowContainer tr"));

        if (!invoiceData.supplier) {
            alert('Select a supplier before recording this delivery.');
            return;
        }
        if (invoiceData.extra_fees < 0) {
            alert('Extra charges cannot be negative.');
            return;
        }

        if (invoiceData.stock_items.length === 0) {
            alert("Add at least one item with a fish size, positive quantity, weight, and rate.");
            return;
        }
        if (invoiceData.received_items.length === 0) {
            alert('Record the actual received weight for at least one fish size.');
            return;
        }

        try {
            console.log(invoiceData);
            const response = await apiFetch("/api/supply-invoices/", {
                method: "POST",
                body: JSON.stringify(invoiceData),
            });

            if (response.ok) {
                alert("Supplier claim and actual received stock recorded. Available stock now uses the actual weights.");
                closeSupplyModal();
                loadLiveStock();
                fetchPastSupplyInvoices();
            } else {
                const errData = await response.json();
                const errors = errData.detail || Object.entries(errData)
                    .map(([field, messages]) => `${field}: ${Array.isArray(messages) ? messages.join(', ') : messages}`)
                    .join('\n');
                console.error('Supply invoice validation failed:', errData, invoiceData);
                alert(`Could not save supply invoice.\n${errors || 'Please review the entered data.'}`);
            }
        } catch (err) {
            console.error("Submission error:", err);
            alert("Network error while processing supply invoice.");
        }
    }

    /* --- Analytics Chart Initialization & Updates --- */
    function initAnalyticsChart() {
        const ctx = document.getElementById('inventoryAnalyticsChart').getContext('2d');
        analyticsChart = new Chart(ctx, {
            type: 'bar',
            data: {
                labels: [],
                datasets: [{
                    label: 'Supply Received (KG)',
                    data: [],
                    backgroundColor: '#00509E',
                    borderRadius: 6,
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: { display: false }
                },
                scales: {
                    y: {
                        beginAtZero: true,
                        grid: { color: '#f1f5f9' },
                        title: { display: true, text: 'Total Weight (KG)' }
                    },
                    x: {
                        grid: { display: false }
                    }
                }
            }
        });
    }

    function updateChartData(type) {
        let labels = [];
        let values = [];

        if (type === 'day') {
            labels = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
            values = Array(7).fill(0);

            allInvoicesData.forEach(inv => {
                if (inv.timestamp) {
                    const d = new Date(inv.timestamp);
                    const dayIdx = (d.getDay() + 6) % 7; // Convert Sun-Sat to Mon-Sun
                    values[dayIdx] += parseFloat(inv.total_weight || 0);
                }
            });
        } else if (type === 'week') {
            labels = ['Week 1', 'Week 2', 'Week 3', 'Week 4'];
            values = Array(4).fill(0);

            allInvoicesData.forEach(inv => {
                if (inv.timestamp) {
                    const dateNum = new Date(inv.timestamp).getDate();
                    const weekIdx = Math.min(Math.floor((dateNum - 1) / 7), 3);
                    values[weekIdx] += parseFloat(inv.total_weight || 0);
                }
            });
        } else if (type === 'month') {
            labels = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
            values = Array(12).fill(0);

            allInvoicesData.forEach(inv => {
                if (inv.timestamp) {
                    const monthIdx = new Date(inv.timestamp).getMonth();
                    values[monthIdx] += parseFloat(inv.total_weight || 0);
                }
            });
        }

        analyticsChart.data.labels = labels;
        analyticsChart.data.datasets[0].data = values;
        analyticsChart.update();
    }

    function renderSpoilages(spoilages) {
        const escapeHtml = (value) => String(value ?? '').replace(/[&<>"']/g, (character) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[character]));
        const groups = spoilages.reduce((byDay, entry) => { (byDay[entry.day_recorded] ||= []).push(entry); return byDay; }, {});
        document.getElementById('spoilageGroups').innerHTML = Object.entries(groups).map(([day, entries]) => {
            const heading = new Date(`${day}T12:00:00`).toLocaleDateString('en-KE', { weekday: 'long', year: 'numeric', month: 'long', day: 'numeric' });
            const entriesHtml = entries.map((entry) => `<li><span>Size ${escapeHtml(entry.fish_size_name || entry.fish_size)} · ${escapeHtml(entry.quantity)} pieces · ${Number(entry.weight).toFixed(2)} kg</span><small>Recorded by ${escapeHtml(entry.recorded_by_name || entry.recorded_by)}</small></li>`).join('');
            return `<section class="spoilage-day-group"><h4 class="spoilage-day-heading">${escapeHtml(heading)}</h4><ul class="spoilage-list">${entriesHtml}</ul></section>`;
        }).join('') || '<p class="text-center">No spoilages recorded.</p>';
    }

    async function recordSpoilage(event) {
        event.preventDefault();
        const response = await apiFetch('/api/spoilages/', { method: 'POST', body: JSON.stringify({ fish_size: document.getElementById('spoilageFishSize').value, quantity: Number(document.getElementById('spoilageQuantity').value), weight: document.getElementById('spoilageWeight').value }) });
        if (!response.ok) return alert(`Could not record spoilage: ${JSON.stringify(await response.json())}`);
        event.currentTarget.reset();
        event.currentTarget.classList.add('hidden');
        await Promise.all([loadLiveStock(), loadSpoilages()]);
    }
});
