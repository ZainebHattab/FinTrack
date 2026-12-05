# FinTrack: contract for Days 2-3 (users app)

Owner of this file: Zaineb (back-end). Consumer: Chaima (templates).
If you want to change a name below, say it in a PR and update this file in the same PR.

## General rules

- **No URL namespaces.** Use bare names: `{% url 'login' %}`, never `{% url 'users:login' %}`.
- All user pages live under the prefix `/users/`.
- Every template starts with `{% extends 'base.html' %}` and fills these blocks (to be defined in `base.html`): `{% block title %}` and `{% block content %}`.
- `base.html` must display Django messages (`{% if messages %}` ... `{% for message in messages %}` ... `message.message`, `message.tags`) and use `user.is_authenticated` for the navbar. `user` is available in every template with no work from the view.
- Every form template needs `{% csrf_token %}` inside `<form method="post">`.
- Forms already put the Bootstrap class `form-control` on their inputs, so `{{ field }}` renders styled. You handle the label, the layout and the errors.
- Error display: `{{ form.non_field_errors }}` for global errors, `{{ field.errors }}` for each field.
- **Logout must be a POST** (Django 5+ refuses GET). Use a small form with `{% csrf_token %}` and a button, not a link.

## Pages

| Page | URL name | Path | Template | Needs login |
|---|---|---|---|---|
| Register | `register` | `/users/register/` | `templates/users/register.html` | No |
| Login | `login` | `/users/login/` | `templates/users/login.html` | No |
| Logout | `logout` | `/users/logout/` (POST) | none (redirects to `login`) | Yes |
| Password reset: ask for email | `password_reset` | `/users/password-reset/` | `templates/users/password_reset_form.html` | No |
| Password reset: email sent | `password_reset_done` | `/users/password-reset/done/` | `templates/users/password_reset_done.html` | No |
| Password reset: set new password | `password_reset_confirm` | `/users/reset/<uidb64>/<token>/` | `templates/users/password_reset_confirm.html` | No |
| Password reset: finished | `password_reset_complete` | `/users/reset/done/` | `templates/users/password_reset_complete.html` | No |
| Profile | `profile` | `/users/profile/` | `templates/users/profile.html` | Yes |

Extra templates for the reset email (plain text, no `extends`):
- `templates/users/password_reset_email.html` (body)
- `templates/users/password_reset_subject.txt` (one line, no line break)

Redirects (already in `settings.py`): after login go to `profile`, after logout go to `login`. Protected pages redirect anonymous users to `login`.

## Forms and context

### Register
- Context: `form`
- Fields: `username`, `email`, `password1`, `password2`
- On success: redirect to `login` with a success message.

### Login
- Context: `form`, `next`
- Fields: `username`, `password`
- Put `<input type="hidden" name="next" value="{{ next }}">` inside the form.
- Add links to `register` and `password_reset`.

### Logout
- No template. Nav item: `<form method="post" action="{% url 'logout' %}">{% csrf_token %}<button type="submit">Log out</button></form>`.

### Password reset: ask for email
- Context: `form`
- Fields: `email`
- On success: redirect to `password_reset_done`.

### Password reset: email sent
- Context: none (static text: "If an account exists for this email, we sent a reset link.").

### Password reset: set new password
- Context: `form`, `validlink` (boolean)
- Fields: `new_password1`, `new_password2`
- If `validlink` is true, show the form. If false, show "This link is invalid or already used" with a link to `password_reset`.
- On success: redirect to `password_reset_complete`.

### Password reset: finished
- Context: none. Show a message and a link to `login`.

### Password reset email (`password_reset_email.html`)
- Context: `protocol`, `domain`, `uid`, `token`, `user`
- Reset link: `{{ protocol }}://{{ domain }}{% url 'password_reset_confirm' uidb64=uid token=token %}`
- In dev the email is printed in the terminal running `runserver`.

### Profile
- Context: `form` (the user's own data); `user` is also available.
- One form, one POST, one submit button. It edits the user and their profile together.
- Fields:

| Field | Type | Required | Widget | Notes |
|---|---|---|---|---|
| `first_name` | text | no | text input | |
| `last_name` | text | no | text input | |
| `email` | email | yes | email input | must be unique |
| `currency` | choice | yes | select | `TND` (default), `EUR`, `USD` |
| `monthly_income` | decimal | no | number input | 2 decimals, must be >= 0, can be empty |

- `username` is displayed with `{{ user.username }}` and is **not editable**.
- Render each field with `{{ form.field_name }}`. The select gets `form-select` instead of `form-control`, so don't add classes yourself.
- On success: redirect back to `profile` with the success message "Profile updated."
## Messages

Success messages use the `success` level (Bootstrap class `alert-success`). Errors use `error` (map `message.tags` `error` to `alert-danger` in `base.html`).

## What you can rely on

- The names in this file will not change without a PR.
- Until my views are merged, your templates can be tested by pointing a temporary view at them, but don't commit that view.
## Accounts (Days 4-5)

All pages need login. A user only sees their own accounts (someone else's account gives a 404).

| Page | URL name | Path | Template |
|---|---|---|---|
| List | `account_list` | `/accounts/` | `templates/accounts/account_list.html` |
| Create | `account_create` | `/accounts/new/` | `templates/accounts/account_form.html` |
| Edit | `account_update` | `/accounts/<int:pk>/edit/` | `templates/accounts/account_form.html` |
| Delete (confirmation) | `account_delete` | `/accounts/<int:pk>/delete/` | `templates/accounts/account_confirm_delete.html` |

No namespaces. Redirect after create, edit and delete: `account_list`, with a success message.

### List
- Context: `accounts` (only the user's own, ordered by name). For each `account`: `account.name`, `account.get_type_display`, `account.currency`, `account.balance` (computed, never stored; a number with 2 decimals).
- Empty list: show an empty state with a link to `account_create`.
- Each row links to `account_update` and `account_delete`.

### Create and edit (same template)
- Context: `form`, and `account` (`None` when creating, the account when editing).
- Fields: `name` (text), `type` (select: Cash, Bank account, Savings, Card), `currency` (select: TND, EUR, USD, default TND), `initial_balance` (number, 2 decimals, can be negative, default 0).
- Use `{{ form.field_name }}`; classes are already added.
- Form action: leave empty (posts to the same URL).

### Delete
- Context: `account`.
- Confirmation page with a `<form method="post">` and `{% csrf_token %}`; a "Cancel" link goes to `account_list`.
- Warning text: deleting an account also deletes its transactions.

## Transactions (Days 6-7)

All pages need login. A user only sees their own categories and transactions (someone else's gives a 404). No namespaces. Redirect after create, edit and delete: the matching list page, with a success message.

### Categories

Each user owns their categories. These defaults are created at signup (and for existing users by a migration):
- Income: Allowance, Salary, Scholarship, Gift, Other
- Expense: Food, Transport, Housing, Education, Health, Entertainment, Shopping, Other

| Page | URL name | Path | Template |
|---|---|---|---|
| List | `category_list` | `/categories/` | `templates/transactions/category_list.html` |
| Create | `category_create` | `/categories/new/` | `templates/transactions/category_form.html` |
| Edit | `category_update` | `/categories/<int:pk>/edit/` | `templates/transactions/category_form.html` |
| Delete (confirmation) | `category_delete` | `/categories/<int:pk>/delete/` | `templates/transactions/category_confirm_delete.html` |

#### List
- Context: `categories` (the user's own, ordered by type then name). For each `category`: `category.name`, `category.type`, `category.get_type_display`.
- Each row links to `category_update` and `category_delete`; the page links to `category_create`.

#### Create and edit (same template)
- Context: `form`, and `category` (`None` when creating, the category when editing).
- Create fields: `name` (text), `type` (select: Income, Expense).
- Edit field: `name` only. The type is not editable; display it with `{{ category.get_type_display }}`.
- A duplicate name for the same type gives an error on `name`.
- Use `{{ form.field_name }}`; classes are already added.
- Form action: leave empty.

#### Delete
- Context: `category`.
- Confirmation page with `<form method="post">` and `{% csrf_token %}`; "Cancel" links to `category_list`.
- If the category has transactions, the deletion is refused: redirect to `category_list` with an `error` message.

### Transactions

| Page | URL name | Path | Template |
|---|---|---|---|
| List | `transaction_list` | `/transactions/` | `templates/transactions/transaction_list.html` |
| Create | `transaction_create` | `/transactions/new/` | `templates/transactions/transaction_form.html` |
| Edit | `transaction_update` | `/transactions/<int:pk>/edit/` | `templates/transactions/transaction_form.html` |
| Delete (confirmation) | `transaction_delete` | `/transactions/<int:pk>/delete/` | `templates/transactions/transaction_confirm_delete.html` |

No detail page.

#### List
- Context:
  - `transactions`: rows of the current page, newest date first. For each `transaction`: `transaction.account.name`, `transaction.category.name`, `transaction.amount`, `transaction.currency`, `transaction.type` (`income` or `expense`), `transaction.get_type_display`, `transaction.date`, `transaction.description`.
  - `filter_form`: bound to the GET params, fields `account`, `category`, `type`, `date_from`, `date_to`. Render it in a `<form method="get">`.
  - `page_obj`, `paginator`, `is_paginated`: 20 per page.
  - `querystring`: current GET params without `page`. Pagination link: `?{% if querystring %}{{ querystring }}&{% endif %}page={{ n }}`.
  - `totals`: list of `{currency, income, expense, net}`, one item per currency among the filtered results, never mixed. Empty list when there are no results.
- Filters (GET params, all optional, combinable): `account` (id), `category` (id), `type` (`income` / `expense`), `date_from`, `date_to` (`YYYY-MM-DD`), `page`.
  - An invalid value shows an error on `filter_form` and is not applied.
- Empty list: show an empty state with a link to `transaction_create`.
- Each row links to `transaction_update` and `transaction_delete`.

#### Create and edit (same template)
- Context: `form`, and `transaction` (`None` when creating, the transaction when editing).
- Fields:

| Field | Type | Required | Widget | Notes |
|---|---|---|---|---|
| `account` | choice | yes | select | only the user's accounts |
| `category` | choice | yes | select | only the user's categories, labelled "Name (Income/Expense)" |
| `amount` | decimal | yes | number input | 2 decimals, must be > 0 |
| `date` | date | yes | date input | defaults to today |
| `description` | text | no | text input | max 200 characters |

- There is no type field: income or expense comes from the category.
- `transaction_create` accepts `?account=<id>` to preselect the account (ignored if it isn't the user's).
- Use `{{ form.field_name }}`; classes are already added (`form-select` for selects).
- Form action: leave empty.

#### Delete
- Context: `transaction`.
- Confirmation page with `<form method="post">` and `{% csrf_token %}`; "Cancel" links to `transaction_list`.

### Account balance
`account.balance` (see Accounts) now includes transactions: income adds, expense subtracts. The templates don't change. Deleting an account deletes its transactions (already in the warning text of the delete page).

### Not in this task
Monthly budgets, dashboard charts, CSV import/export (later days; they will get their own sections).

## Budgets and alerts (Days 8-9)

All pages need login. A user only sees their own budgets and alerts (someone else's gives a 404). Prefix `/budgets/`. No namespaces.

| Page | URL name | Path | Template | Method |
|---|---|---|---|---|
| Budget list | `budget_list` | `/budgets/` | `templates/budgets/budget_list.html` | GET |
| Create | `budget_create` | `/budgets/new/` | `templates/budgets/budget_form.html` | GET, POST |
| Edit | `budget_update` | `/budgets/<int:pk>/edit/` | `templates/budgets/budget_form.html` | GET, POST |
| Delete (confirmation) | `budget_delete` | `/budgets/<int:pk>/delete/` | `templates/budgets/budget_confirm_delete.html` | GET, POST |
| Alert list | `alert_list` | `/budgets/alerts/` | `templates/budgets/alert_list.html` | GET |
| Mark one alert read | `alert_mark_read` | `/budgets/alerts/<int:pk>/read/` | none (redirects to `alert_list`) | POST |
| Mark all alerts read | `alert_mark_all_read` | `/budgets/alerts/read-all/` | none (redirects to `alert_list`) | POST |

Redirect after create, edit and delete: `budget_list`, with the success messages "Budget created.", "Budget updated.", "Budget deleted.".

### Rules

- A budget is for one expense category, one month and one currency. Only transactions of the user's accounts **in the budget's currency**, in that category and that month, count as spent. Amounts of different currencies are never added.
- One budget per user + category + month + currency. A duplicate shows a form error in `form.non_field_errors`.
- Spent is always computed from transactions, never stored.
- Alerts are raised at 80% and 100% of the limit and follow the current state: if spending drops back under a threshold (transaction edited or deleted), that alert disappears.

### Global context (every template)

- `unread_alerts_count` (integer, 0 for anonymous users). Use it for a badge on the navbar link to `alert_list`.

### List
- Context: `budgets` (only the user's own, for the selected month, ordered by category name), `month` (date, 1st of the selected month, default = current month), `prev_month` and `next_month` (strings `YYYY-MM`).
- Month navigation: links to `?month=YYYY-MM`.
- For each `budget`:
  - `budget.category.name`, `budget.currency`, `budget.limit_amount` (2 decimals)
  - `budget.spent` and `budget.remaining` (2 decimals; remaining can be negative)
  - `budget.percent` (integer, can be above 100)
  - `budget.bar_percent` (integer, 0 to 100, for the progress bar width)
  - `budget.status`: `ok` (< 80%), `warning` (80% to 99%), `exceeded` (>= 100%). Suggested mapping: `bg-success`, `bg-warning`, `bg-danger`.
- Empty list: empty state with a link to `budget_create`.
- Each row links to `budget_update` and `budget_delete`.

### Create and edit (same template)
- Context: `form`, and `budget` (`None` when creating).
- Fields:

| Field | Type | Required | Widget | Notes |
|---|---|---|---|---|
| `category` | choice | yes | select | only the user's own **expense** categories |
| `month` | month | yes | month input (`type="month"`) | sent and displayed as `YYYY-MM` |
| `currency` | choice | yes | select | `TND`, `EUR`, `USD`; default = profile currency |
| `limit_amount` | decimal | yes | number input | 2 decimals, must be > 0 |

- Use `{{ form.field_name }}`; classes are already added. Form action: leave empty.

### Delete
- Context: `budget`. Confirmation page with `<form method="post">` and `{% csrf_token %}`; "Cancel" link goes to `budget_list`.
- Warning text: deleting a budget also deletes its alerts.

### Alert list
- Context: `alerts` (only the user's own, newest first).
- For each `alert`: `alert.message` (ready-to-display text), `alert.threshold` (80 or 100), `alert.is_read`, `alert.created_at`, `alert.budget.category.name`.
- Unread alerts should stand out. Threshold 80 = warning style, 100 = danger style.
- Each unread alert has a small form `<form method="post" action="{% url 'alert_mark_read' alert.pk %}">{% csrf_token %}<button>Mark as read</button></form>`.
- One more form posting to `alert_mark_all_read` ("Mark all as read").
- Empty list: empty state text.