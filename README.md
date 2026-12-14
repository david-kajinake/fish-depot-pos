# Fresh Victoria Fish POS

**Fresh Victoria Fish POS** is a high-performance, professional-grade business management and point-of-sale (POS) system built specifically for fish depots handling retail and wholesale distribution. Designed with a strictly decoupled, stateless architecture, the backend provides a robust REST API while the web frontend operates as a modern client-side application independent of Django server sessions.

---

## 🎨 Design Palette & Visual Identity

The interface is crafted using a clean, modern color palette optimized for high-volume operational speed and clarity:
*   **Ocean Blue (`#00509E`)**: Primary brand and header accent.
*   **Coral (`#FF6B6B`)**: Action warnings and attention badges.
*   **Emerald Green (`#10B981`)**: Positive balances, successful transactions, and stock indicators.

---

## 🚀 Architecture & Technical Highlights

*   **Stateless Authentication**: Powered by **SimpleJWT** for all client devices (web frontend, desktop app, mobile app). Token-authenticated endpoints keep the server decoupled with zero reliance on Django server sessions.
*   **Asynchronous Background Tasks**: Utilizes **Celery** backed by **Redis** to offload heavy operations, such as dynamic ReportLab PDF generation and automated email dispatches, ensuring zero UI lag.
*   **Client-Driven UI Permitting**: HTML templates serve as a neutral shell; permissions and role-based feature gating (e.g., Admin Automation tabs) are evaluated dynamically on the client via `/api/auth/me/`.
*   **Containerized Environment**: Fully containerized using **Docker Compose** for seamless multi-service orchestration (Django web server, Celery worker, and Redis broker).

---

## 🛠️ Tech Stack

*   **Backend**: Python, Django, Django REST Framework (DRF), SimpleJWT, Django Q2, Celery, Redis.
*   **Frontend**: Vanilla JavaScript (ES Modules), HTML5, CSS3, Chart.js.
*   **Document Generation**: ReportLab (dynamic PDF statement compilation).
*   **Database**: SQLite (Development) / PostgreSQL compatible.
*   **DevOps & Infrastructure**: Docker, Docker Compose.

---

## 📦 Core Modules & Features

1. **Inventory & Supply Management**:
   - Live stock tracking by fish sizes and weights.
   - Supply invoice logging and supplier history tracking.
2. **Customer & Supplier Directories**:
   - Comprehensive customer and supplier profiles.
   - Debt balance tracking, payment ledger management, and purchase history views.
3. **Automated & Manual PDF Statements**:
   - Asynchronous PDF statement generation for customer balances, sales history, supplier deliveries, and expenses using **ReportLab**.
   - Direct email dispatch via SMTP.
4. **Expense Tracking & Analytics**:
   - Daily expense grouping with multi-view comparison charts (Time & Item analytics via Chart.js).
5. **Admin User Management & Granular Permission Matrix**:
   - Toggleable Table and Card views for registered staff and operators.
   - SQL-style permission matrix allowing fine-grained control over operations:
     * *Can call it a day*
     * *Can record sales & stock supply*
     * *Can record expenses & debt payments*
     * *Can send customer messages (SMS/WhatsApp)*
     * *Can edit customer/supplier information*
     * *Can generate statements*
6. **Dynamic Settings & Automation**:
   - System automation rules (auto-send receipts, automated bills, full-day statement dispatches, suspicious login alerts).
   - Personal display preferences (dark/light themes, font family, scaling, notification sounds).

---

## Prpject Structure

 fish-depot-pos/
    ├── README.md
    ├── docker-compose.yml
    ├── Dockerfile
    ├── manage.py
    ├── requirements.txt
    ├── .dockerignore
    ├── api/
    │   ├── __init__.py
    │   ├── admin.py
    │   ├── apps.py
    │   ├── authentication.py
    │   ├── models.py
    │   ├── permissions.py
    │   ├── serializers.py
    │   ├── tasks.py
    │   ├── tests.py
    │   ├── urls.py
    │   ├── views.py
    │   ├── migrations/
    │   │   ├── 0013_spoilage.py
    │   │   ├── 0014_systemsetting_automation_targets.py
    │   │   ├── 0015_alter_fishsize_id.py
    │   │   ├── 0016_user_can_modify_fish_size.py
    │   │   ├── 0017_expense_recorded_by.py
    │   │   ├── 0018_supplyinvoice_recorded_by_balancepayment_recorded_by.py
    │   │   ├── 0019_alter_day_id.py
    │   │   ├── 0020_sale_total_weight.py
    │   │   ├── 0021_received_stock_and_reconciliation.py
    │   │   ├── 0022_received_stock_weight_loss.py
    │   │   ├── 0023_backfill_legacy_received_stock.py
    │   │   └── 0024_remove_fishsize_current_stock_qty.py
    │   └── utils/
    │       ├── __init__.py
    │       ├── generate_statement.py
    │       ├── updates.py
    │       └── q2/
    │           └── tasks_q2.py
    ├── core/
    │   ├── __init__.py
    │   ├── asgi.py
    │   ├── celery.py
    │   ├── middleware.py
    │   ├── settings.py
    │   ├── task_handler_config.py
    │   ├── urls.py
    │   └── wsgi.py
    └── frontend/
        ├── __init__.py
        ├── admin.py
        ├── apps.py
        ├── context_processors.py
        ├── models.py
        ├── tests.py
        ├── urls.py
        ├── views.py
        ├── static/
        │   └── frontend/
        │       ├── css/
        │       │   ├── analytics.css
        │       │   ├── base.css
        │       │   ├── customer-details.css
        │       │   ├── customers.css
        │       │   ├── day-details.css
        │       │   ├── expenses.css
        │       │   ├── home.css
        │       │   ├── inventory.css
        │       │   ├── login.css
        │       │   ├── sales-form.css
        │       │   ├── sales.css
        │       │   ├── settings.css
        │       │   ├── supplier-details.css
        │       │   ├── suppliers.css
        │       │   ├── theme.css
        │       │   └── user-details.css
        │       └── js/
        │           ├── analytics.js
        │           ├── base.js
        │           ├── customer-details.js
        │           ├── customers.js
        │           ├── day-details.js
        │           ├── expense-details.js
        │           ├── expenses.js
        │           ├── home.js
        │           ├── i18n.js
        │           ├── inventory.js
        │           ├── sales.js
        │           ├── session.js
        │           ├── settings.js
        │           ├── supplier-details.js
        │           ├── suppliers.js
        │           ├── user-details.js
        │           ├── user-settings.js
        │           └── utils/
        │               ├── inventory-utils.js
        │               ├── salesUtils.js
        │               ├── statementTasks.js
        │               └── tasksUtils.js
        └── templates/
            ├── authentication/
            │   └── login.html
            └── frontend/
                ├── analytics.html
                ├── base.html
                ├── customer-details.html
                ├── customers.html
                ├── day-details.html
                ├── expense-details.html
                ├── expenses.html
                ├── home.html
                ├── inventory.html
                ├── sales.html
                ├── settings.html
                ├── supplier-details.html
                ├── suppliers.html
                ├── user-details.html
                └── components/
                    ├── balance_payment_form_component.html
                    ├── customer_detail_balance_payment_form_component.html
                    ├── customer_detail_message_form_component.html
                    ├── customer_edit_form_component.html
                    ├── customer_form_component.html
                    ├── customer_message_form_component.html
                    ├── customer_statement_form_component.html
                    ├── expense_form_component.html
                    └── sales_form_component.html


## 🚀 Getting Started & Installation

### Prerequisites
*   Python 3.13+
*   Docker & Docker Compose (Recommended)
*   Redis (If running locally without Docker)

### Option 1: Running with Docker Compose (Recommended)
Spin up the entire stack (Django, Redis, and Celery worker) simultaneously:

1. Clone the repository:
   ```bash
   git clone https://github.com/david-kajinake/fish-depot-pos.git
   cd fish-depot-pos

2. Create a separate branch with your prefered name
3. Add your modifications
4. Commit and push to the branch you created
5. Create a pull request 
