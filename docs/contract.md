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
## Transactions (app `transactions`)

All pages require login. Other users' objects return 404. No namespaces.

### Categories

Each user owns their categories. Defaults are created at signup.
- Income: Allowance, Salary, Scholarship, Gift, Other
- Expense: Food, Transport, Housing, Education, Health, Entertainment, Shopping, Other

| Page | URL | URL name | Template |
|---|---|---|---|
| List | `/categories/` | `category_list` | `transactions/category_list.html` |
| Create | `/categories/new/` | `category_create` | `transactions/category_form.html` |
| Edit | `/categories/<int:pk>/edit/` | `category_update` | `transactions/category_form.html` |
| Delete | `/categories/<int:pk>/delete/` | `category_delete` | `transactions/category_confirm_delete.html` |

- Success URL for all: `category_list`.
- Forms:
  - Create: `name`, `type` (`income`/`expense`).
  - Edit: `name` only; `type` is read-only after creation.
- Duplicate (name, type) for the same user gives a form error on `name`.
- Delete is refused if the category has transactions. The user is redirected to `category_list` with an error message.
- Context:
  - `category_list`: `categories` (all of the user's categories, ordered by type then name). Each has `name`, `type`, `get_type_display`.
  - Form pages: `form`. Edit and delete also get `object` / `category`.

### Transactions

| Page | URL | URL name | Template |
|---|---|---|---|
| List | `/transactions/` | `transaction_list` | `transactions/transaction_list.html` |
| Create | `/transactions/new/` | `transaction_create` | `transactions/transaction_form.html` |
| Edit | `/transactions/<int:pk>/edit/` | `transaction_update` | `transactions/transaction_form.html` |
| Delete | `/transactions/<int:pk>/delete/` | `transaction_delete` | `transactions/transaction_confirm_delete.html` |

- Success URL for all: `transaction_list`. There is no detail page.
- Form fields (`TransactionForm`): `account`, `category`, `amount` (> 0), `date` (defaults to today, `type="date"` widget), `description` (optional, max 200).
  - `account` offers only the user's accounts.
  - `category` offers only the user's categories, labelled "Name (Income/Expense)".
  - The sign comes from the category, so the form has no type field.
- `transaction_create` accepts optional `?account=<id>` to preselect the account (ignored if not the user's).

**List filters (GET params, all optional, combinable):**
`account` (id), `category` (id), `type` (`income`/`expense`), `date_from`, `date_to` (`YYYY-MM-DD`), `page`.
- Invalid values show errors on `filter_form` and are not applied.
- Ordering: newest date first.
- Pagination: 20 per page.

**Context for `transaction_list`:**
- `transactions`: the current page's rows. Each has `account` (`.name`, `.currency`), `category` (`.name`), `amount`, `currency`, `type`, `date`, `description`.
- `filter_form`: bound to GET. Fields `account`, `category`, `type`, `date_from`, `date_to`.
- `page_obj`, `paginator`, `is_paginated`.
- `querystring`: current GET params without `page`, for pagination links (`?{{ querystring }}&page=2`).
- `totals`: a list of the filtered results' totals per currency, never mixed. Each item is `{currency, income, expense, net}`. Empty list if there are no results.

**Context for form and delete pages:**
- `form` (create, edit), `object` / `transaction` (edit, delete).

### Account balance
`Account.balance` stays a computed property (initial balance + income − expense of the account's transactions). Deleting an account deletes its transactions.

### Not in this task (planned)
Monthly budgets per category, dashboard charts, CSV import/export.