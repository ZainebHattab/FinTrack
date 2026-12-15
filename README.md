# FinTrack

FinTrack is a personal finance web app for students. It lets you track your accounts and transactions, set monthly budgets with alerts, follow savings goals, import and export your data as CSV, and see everything on a dashboard with charts.

Built with Django, Bootstrap and Chart.js as a two-week project by a team of two.

## Features

- **Users**: registration, login, logout, password reset by email, and a profile (name, email, preferred currency, monthly income).
- **Accounts**: cash, bank account, savings and card accounts. The balance is always computed (initial balance + transactions), never stored.
- **Transactions and categories**: income and expense categories (a default set is created at signup) and transactions with amount, date and description. Filtering, edit and delete.
- **Budgets and alerts**: a monthly limit per category. An alert is raised at 80% and at 100% of the limit, with an unread counter in the navbar.
- **Savings goals**: set a target, add contributions, follow the progress.
- **CSV import and export**: export your transactions, or import a file using the provided template. The import is all-or-nothing and limited to 1 MB and 1000 rows.
- **Dashboard**: three charts summarising your finances.
- **Privacy**: a user only sees their own data (anyone else's object returns a 404).

All amounts are handled **per currency** (TND, EUR, USD). FinTrack never adds amounts across currencies.

## Tech stack

| Layer | Technology |
|---|---|
| Language | Python 3.14 |
| Framework | Django 6.1 (class-based views, Django templates) |
| Database | PostgreSQL (via `psycopg` 3) |
| Front-end | Bootstrap, Chart.js |
| Configuration | `python-dotenv` (`.env` file) |

Python dependencies are pinned in `requirements.txt`.

## Project structure

```
fintrack/        project settings, root URLs, WSGI/ASGI
users/           custom User (unique email), Profile, authentication, profile page
accounts/        Account model and CRUD
transactions/    Category, Transaction, CSV import/export (csvutils.py), dashboard (dashboard.py)
budgets/         Budget, Alert, SavingsGoal, GoalContribution
templates/       HTML templates (base.html + one folder per app)
static/          static files
docs/            docs/contract.md: URL names, templates, form fields and context variables
manage.py
requirements.txt
.env.example
```

## Setup

### Prerequisites

- Python 3.14
- PostgreSQL
- Git

### 1. Clone the repository

```bash
git clone <repository-url>
cd fintrack
```

### 2. Create and activate a virtual environment

**Windows (PowerShell)**

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

If PowerShell refuses to run the script, allow it once for your user and retry:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

**macOS / Linux**

```bash
python3 -m venv venv
source venv/bin/activate
```

### 3. Install the requirements

```bash
python -m pip install -r requirements.txt
```

> **Windows note:** always use `python -m pip install ...` and not `pip install ...`. The `pip.exe` launcher breaks when a virtual environment is moved or renamed.

### 4. Create the PostgreSQL database

Open `psql` as a superuser (for example `psql -U postgres`) and run:

```sql
CREATE USER fintrack_user WITH PASSWORD 'your_password' CREATEDB;
CREATE DATABASE fintrack OWNER fintrack_user;
```

`CREATEDB` is needed because Django creates a temporary test database when you run the tests.

### 5. Configure the environment

Copy `.env.example` to `.env`, then edit `.env` and put your own password in `DB_PASSWORD`.

**Windows (PowerShell)**

```powershell
Copy-Item .env.example .env
```

**macOS / Linux**

```bash
cp .env.example .env
```

| Variable | Meaning | Default in `.env.example` |
|---|---|---|
| `DB_NAME` | database name | `fintrack` |
| `DB_USER` | database user | `fintrack_user` |
| `DB_PASSWORD` | database password | *(set your own)* |
| `DB_HOST` | database host | `localhost` |
| `DB_PORT` | database port | `5432` |

The `.env` file is ignored by Git. Never commit it.

### 6. Apply the migrations

```bash
python manage.py migrate
```

### 7. Create an admin user (optional)

```bash
python manage.py createsuperuser
```

The admin site is available at `/admin/`.

### 8. Run the development server

```bash
python manage.py runserver
```

Open <http://127.0.0.1:8000/>. The home page redirects to your accounts list (and to the login page if you are not signed in).

In development, emails (such as password reset links) are not sent: they are printed in the terminal running `runserver`.

## Running the tests

```bash
python manage.py check
python manage.py test
```

The full suite (329 tests) takes a few minutes.

Optional, to measure coverage (`coverage` is not in `requirements.txt`):

```bash
python -m pip install coverage
coverage run manage.py test
coverage report
```

## URL overview

There are no URL namespaces: URL names are used directly (`{% url 'login' %}`). The full list of names, templates, form fields and context variables is in [`docs/contract.md`](docs/contract.md).

| Area | Path | URL name |
|---|---|---|
| Home (redirects to accounts) | `/` | `home` |
| Register | `/users/register/` | `register` |
| Login | `/users/login/` | `login` |
| Logout (POST) | `/users/logout/` | `logout` |
| Password reset | `/users/password-reset/` | `password_reset` |
| Profile | `/users/profile/` | `profile` |
| Accounts | `/accounts/` | `account_list` |
| New / edit / delete account | `/accounts/new/`, `/accounts/<id>/edit/`, `/accounts/<id>/delete/` | `account_create`, `account_update`, `account_delete` |
| Categories | `/categories/` | `category_list` |
| New / edit / delete category | `/categories/new/`, `/categories/<id>/edit/`, `/categories/<id>/delete/` | `category_create`, `category_update`, `category_delete` |
| Transactions | `/transactions/` | `transaction_list` |
| New / edit / delete transaction | `/transactions/new/`, `/transactions/<id>/edit/`, `/transactions/<id>/delete/` | `transaction_create`, `transaction_update`, `transaction_delete` |
| CSV export | `/transactions/export/` | `transaction_export` |
| CSV import | `/transactions/import/` | `transaction_import` |
| CSV import template | `/transactions/import/template/` | `transaction_import_template` |
| Dashboard | `/dashboard/` | `dashboard` |
| Budgets | `/budgets/` | `budget_list` |
| New / edit / delete budget | `/budgets/new/`, `/budgets/<id>/edit/`, `/budgets/<id>/delete/` | `budget_create`, `budget_update`, `budget_delete` |
| Alerts | `/budgets/alerts/` | `alert_list` |
| Mark alerts as read | `/budgets/alerts/<id>/read/`, `/budgets/alerts/read-all/` | `alert_mark_read`, `alert_mark_all_read` |
| Savings goals | `/goals/` | `goal_list` |
| New / detail / edit / delete goal | `/goals/new/`, `/goals/<id>/`, `/goals/<id>/edit/`, `/goals/<id>/delete/` | `goal_create`, `goal_detail`, `goal_update`, `goal_delete` |
| Add / remove a contribution | `/goals/<id>/contribute/`, `/goals/contributions/<id>/delete/` | `goal_contribute`, `contribution_delete` |

## Team

| Member | Role | Scope |
|---|---|---|
| Zaineb | Back-end (Person A) | models, views, forms, business logic, tests |
| Chaima | Front-end (Person B) | templates, Bootstrap, charts |

## Documentation

- [Use case diagram](docs/diagrams/use_case_diagram.png)
- [Class diagram](docs/diagrams/class_diagram.png)
- [Contract for the templates](docs/contract.md)

## Known limitations

- Deleting a category that has no transactions also deletes its budgets and their alerts. A category that has transactions cannot be deleted.
- There is no currency conversion: dashboards, budgets and totals are computed per currency.
- The CSV import does not detect duplicates: importing the same file twice creates the transactions twice.
- The currency of an account is locked once the account has transactions.